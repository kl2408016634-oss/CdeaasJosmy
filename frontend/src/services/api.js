/**
 * API Service Layer
 *
 * All communication with the FastAPI backend happens through this file.
 * The frontend sends JSON requests and receives JSON responses.
 *
 * Security notes:
 * - Firebase ID token is sent as Bearer token in Authorization header
 * - No encryption keys are ever sent to or received from the backend
 * - File content is encrypted client-side BEFORE being sent to the backend
 */

// Local default; production: set REACT_APP_API_URL in .env before `npm run build`
const API_BASE_URL = process.env.REACT_APP_API_URL || 'http://127.0.0.1:8000';

(function warnIfInvalidAppRunnerBase() {
  try {
    const host = new URL(API_BASE_URL).hostname.toLowerCase();
    if (host === 'awsapprunner.com' || host === 'www.awsapprunner.com') {
      console.warn(
        '[CDEaaS] REACT_APP_API_URL is wrong: use the full URL from AWS ' +
        '(https://<id>.<region>.awsapprunner.com), not https://awsapprunner.com'
      );
    }
  } catch (_) {
    /* ignore bad URL */
  }
})();

/**
 * Helper: Make an authenticated API request.
 * Automatically attaches the Firebase token from localStorage.
 */
async function apiRequest(endpoint, options = {}) {
  const token = localStorage.getItem('firebaseToken');

  const headers = {
    ...options.headers,
  };

  // Add auth header if token exists
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  // Add JSON content type only when there's a body that isn't FormData
  if (options.body && !(options.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
  }

  const response = await fetch(`${API_BASE_URL}${endpoint}`, {
    ...options,
    headers,
  });

  if (response.status === 401) {
    localStorage.removeItem('firebaseToken');
    window.dispatchEvent(new Event('auth:unauthorized'));
    const error = await response.json().catch(() => ({ detail: 'Unauthorized' }));
    throw new Error(error.detail || 'Unauthorized');
  }

  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: 'Request failed' }));
    throw new Error(error.detail || `HTTP ${response.status}`);
  }

  return response.json();
}


// ── Authentication ──────────────────────────────────────────────

/**
 * Get current authenticated user's profile.
 * Returns user object on success. On 401 (invalid/expired token), returns null
 * so the app can clear the token without throwing (avoids console noise on load).
 */
export async function getCurrentUser() {
  const token = localStorage.getItem('firebaseToken');
  if (!token) return null;

  const response = await fetch(`${API_BASE_URL}/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
  });

  if (response.status === 401) {
    localStorage.removeItem('firebaseToken');
    return null;
  }

  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: 'Request failed' }));
    throw new Error(error.detail || `HTTP ${response.status}`);
  }

  return response.json();
}

/**
 * Logout — calls backend to create LOGOUT audit event.
 * MUST be called BEFORE clearing the local token.
 * Security: LOGOUT must be recorded by the backend, not frontend only.
 */
export async function logoutUser() {
  return apiRequest('/auth/logout', { method: 'POST' });
}

/**
 * Login with email and password (step 1 of 2).
 *
 * Returns EITHER:
 *   { step: "otp_required", login_token, expires_in_minutes, message, email_sent? }
 *   — password correct; email_sent false if SMTP failed; call verifyLoginOTP() next
 *
 * Throws on failure (wrong password, suspended, etc.).
 */
export async function loginUser(email, password) {
  const response = await fetch(`${API_BASE_URL}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: 'Login failed' }));
    throw new Error(error.detail || `HTTP ${response.status}`);
  }

  return response.json();
}

/**
 * While on login OTP step (before Bearer token): fetch simulated inbox body using login_token.
 */
export async function fetchLoginSimulatedEmail(loginToken) {
  const q = new URLSearchParams({ login_token: loginToken });
  const response = await fetch(`${API_BASE_URL}/auth/login-sim-email?${q.toString()}`, {
    method: 'GET',
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: 'Could not load demo inbox' }));
    throw new Error(error.detail || `HTTP ${response.status}`);
  }
  return response.json();
}

/**
 * Verify login OTP (step 2 of 2).
 *
 * Called after loginUser() returns { step: "otp_required" }.
 * Returns { token, user } on success, throws on failure.
 */
export async function verifyLoginOTP(loginToken, otpCode) {
  const response = await fetch(`${API_BASE_URL}/auth/verify-login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ login_token: loginToken, otp_code: otpCode }),
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: 'Verification failed' }));
    throw new Error(error.detail || `HTTP ${response.status}`);
  }

  return response.json();
}

/**
 * Register a new user with email, password, and display name.
 * Returns { token, user } on success, throws on failure.
 */
export async function registerUser(email, password, displayName) {
  const response = await fetch(`${API_BASE_URL}/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      email,
      password,
      display_name: displayName,
    }),
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: 'Registration failed' }));
    throw new Error(error.detail || `HTTP ${response.status}`);
  }

  return response.json();
}


// ── Encrypted Files ─────────────────────────────────────────────

/**
 * Upload an encrypted file to the backend.
 *
 * IMPORTANT: The file must be encrypted BEFORE calling this function.
 * The backend never sees plaintext file content.
 *
 * @param {Blob} encryptedBlob - The encrypted file data
 * @param {string} originalFilename - The original filename (for metadata)
 * @param {string} iv - The initialization vector (hex string)
 * @param {string} fileHash - SHA-256 hash of the encrypted blob
 */
export async function uploadEncryptedFile(encryptedBlob, originalFilename, iv, fileHash, options = {}) {
  const formData = new FormData();
  formData.append('file', encryptedBlob, 'encrypted.bin');
  formData.append('original_filename', originalFilename);
  formData.append('iv', iv);
  formData.append('file_hash', fileHash);

  // Security level metadata
  if (options.securityLevel) formData.append('security_level', options.securityLevel);
  if (options.algorithm) formData.append('encryption_algorithm', options.algorithm);
  if (options.iterations) formData.append('pbkdf2_iterations', String(options.iterations));
  if (options.salt) formData.append('salt', options.salt);

  return apiRequest('/files/upload', {
    method: 'POST',
    body: formData,
  });
}

/**
 * List all encrypted files for the current user.
 * Returns metadata only, never file content.
 */
export async function listEncryptedFiles() {
  return apiRequest('/files/list');
}

/**
 * Get metadata for a specific encrypted file.
 */
export async function getFileMetadata(fileId) {
  return apiRequest(`/files/${fileId}`);
}

/**
 * Delete an encrypted file.
 * Normal user (owner) delete: no OTP required. Admin: OTP required.
 */
export async function deleteEncryptedFile(fileId) {
  return apiRequest(`/files/${fileId}`, { method: 'DELETE' });
}

/**
 * Cancel the current user's own scheduled file deletion. No OTP required (owner only).
 */
export async function cancelOwnScheduledDelete(fileId) {
  return apiRequest(`/files/${fileId}/cancel-scheduled-delete`, { method: 'POST' });
}

/**
 * Download an encrypted file blob from the backend.
 * Returns the raw encrypted ArrayBuffer (NOT decrypted).
 * Client must decrypt this locally using the encryption password.
 */
export async function downloadEncryptedFile(fileId) {
  const token = localStorage.getItem('firebaseToken');
  const response = await fetch(`${API_BASE_URL}/files/${fileId}/download`, {
    headers: { 'Authorization': `Bearer ${token}` },
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: 'Failed to download encrypted file' }));
    throw new Error(error.detail || `HTTP ${response.status}`);
  }
  return response.arrayBuffer();
}


// ── OTP Verification ────────────────────────────────────────────

/**
 * Request an OTP for step-up auth.
 * @param {string} fileId - File ID (required for file-related actions)
 * @param {string} [actionType='decrypt'] - One of: decrypt, access_approve, schedule_delete, force_delete, file_delete
 */
export async function requestOTP(fileId, actionType = 'decrypt') {
  return apiRequest('/otp/request', {
    method: 'POST',
    body: JSON.stringify({ file_id: fileId, action_type: actionType }),
  });
}

/**
 * Verify an OTP code for step-up auth.
 * @param {string} fileId - File ID
 * @param {string} otpCode - 6-digit code
 * @param {string} [actionType='decrypt'] - Must match the action_type used in requestOTP
 */
export async function verifyOTP(fileId, otpCode, actionType = 'decrypt') {
  const code = typeof otpCode === 'string' ? otpCode.trim() : String(otpCode || '').trim();
  return apiRequest('/otp/verify', {
    method: 'POST',
    body: JSON.stringify({
      file_id: fileId,
      otp_code: code,
      action_type: actionType,
    }),
  });
}


// ── Email Inbox (Simulated) ──────────────────────────────────────

/**
 * Get emails from simulated inbox.
 */
export async function getEmails() {
  return apiRequest('/email/inbox');
}

/**
 * Get unread email count (for notification badge).
 */
export async function getUnreadCount() {
  return apiRequest('/email/unread-count');
}

/**
 * Mark an email as read.
 */
export async function markEmailRead(emailId) {
  return apiRequest(`/email/${emailId}/read`, { method: 'POST' });
}


// ── User Activity ───────────────────────────────────────────────

/**
 * Get recent security activity for current user.
 */
export async function getRecentActivity() {
  return apiRequest('/activity/recent');
}

/**
 * Get security stats for current user.
 */
export async function getUserStats() {
  return apiRequest('/activity/stats');
}

/**
 * Log successful client-side decryption (audit only; no plaintext sent).
 * @param {string} fileId
 * @param {'owner'|'shared'} [context='owner']
 */
export async function logClientDecryptComplete(fileId, context = 'owner') {
  return apiRequest('/activity/client-decrypt-complete', {
    method: 'POST',
    body: JSON.stringify({ file_id: fileId, context }),
  });
}


// ── Access Requests ──────────────────────────────────────────────

/**
 * List ALL encrypted files with public metadata (all users).
 * Returns metadata only — no content, keys, or hashes.
 */
export async function listAllFiles() {
  return apiRequest('/access/files');
}

/**
 * Request access to another user's file.
 */
export async function createAccessRequest(fileId, reason = '') {
  return apiRequest('/access/request', {
    method: 'POST',
    body: JSON.stringify({ file_id: fileId, reason }),
  });
}

/**
 * Get all access requests (incoming + outgoing) for current user.
 */
export async function getAccessRequests() {
  return apiRequest('/access/requests');
}

/**
 * Get count of pending access requests for current user's files.
 */
export async function getPendingAccessCount() {
  return apiRequest('/access/pending-count');
}

/**
 * Approve an access request (requires OTP).
 */
export async function approveAccessRequest(requestId, expiryHours = 24) {
  return apiRequest('/access/approve', {
    method: 'POST',
    body: JSON.stringify({
      request_id: requestId,
      expiry_hours: expiryHours,
    }),
  });
}

/**
 * Reject an access request.
 */
export async function rejectAccessRequest(requestId) {
  return apiRequest('/access/reject', {
    method: 'POST',
    body: JSON.stringify({ request_id: requestId }),
  });
}


/**
 * Download an encrypted file as an approved requester.
 * Returns the raw encrypted ArrayBuffer for client-side decryption.
 */
export async function downloadApprovedFile(fileId) {
  const token = localStorage.getItem('firebaseToken');
  const response = await fetch(`${API_BASE_URL}/access/download/${fileId}`, {
    headers: { 'Authorization': `Bearer ${token}` },
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({ detail: 'Download failed' }));
    throw new Error(error.detail || `HTTP ${response.status}`);
  }
  return response.arrayBuffer();
}

/**
 * Get decryption metadata (salt, IV, iterations) for an approved shared file.
 * This allows the recipient to decrypt client-side if they know the password.
 */
export async function getApprovedFileMetadata(fileId) {
  return apiRequest(`/access/file-metadata/${fileId}`);
}


// ── Notifications ────────────────────────────────────────────────

/**
 * Get all notifications for the current user.
 */
export async function getNotifications() {
  return apiRequest('/notifications/list');
}

/**
 * Get unread notification count for badge display.
 */
export async function getUnreadNotificationCount() {
  return apiRequest('/notifications/unread-count');
}

/**
 * Mark a single notification as read.
 */
export async function markNotificationRead(notificationId) {
  return apiRequest(`/notifications/mark-read/${notificationId}`, { method: 'POST' });
}

/**
 * Mark all notifications as read.
 */
export async function markAllNotificationsRead() {
  return apiRequest('/notifications/mark-all-read', { method: 'POST' });
}

/**
 * Delete a single notification.
 */
export async function deleteNotification(notificationId) {
  return apiRequest(`/notifications/${notificationId}`, { method: 'DELETE' });
}

/**
 * Clear (delete) all notifications for the current user.
 */
export async function clearAllNotifications() {
  return apiRequest('/notifications/clear-all', { method: 'POST' });
}


// ── Approved Files (for dashboard) ───────────────────────────────

/**
 * Get files where current user has approved, non-expired access.
 * Returns metadata + expiry_time for countdown display.
 */
export async function getMyApprovedFiles() {
  return apiRequest('/access/my-approved');
}


// ── Admin Endpoints ─────────────────────────────────────────────

/**
 * Get admin dashboard metrics.
 */
export async function getAdminDashboard() {
  return apiRequest('/admin/dashboard');
}

/**
 * Get audit logs with optional filters.
 */
export async function getAuditLogs(eventType = null, userId = null, resource = null, startDate = null, endDate = null) {
  const params = new URLSearchParams();
  if (eventType) params.append('event_type', eventType);
  if (userId) params.append('user_id', userId);
  if (resource) params.append('resource', resource);
  if (startDate) params.append('start_date', startDate);
  if (endDate) params.append('end_date', endDate);
  const queryString = params.toString() ? `?${params.toString()}` : '';
  return apiRequest(`/admin/audit-logs${queryString}`);
}

/**
 * Export audit logs as CSV. Same filters as getAuditLogs.
 */
export async function exportAuditLogsCsv(eventType = null, userId = null, resource = null, startDate = null, endDate = null) {
  const params = new URLSearchParams();
  if (eventType) params.append('event_type', eventType);
  if (userId) params.append('user_id', userId);
  if (resource) params.append('resource', resource);
  if (startDate) params.append('start_date', startDate);
  if (endDate) params.append('end_date', endDate);
  const queryString = params.toString() ? `?${params.toString()}` : '';
  const token = localStorage.getItem('firebaseToken');
  const res = await fetch(`${API_BASE_URL}/admin/audit-logs/export${queryString}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new Error('Export failed');
  return res.blob();
}

/**
 * Get security alerts (with lifecycle status).
 * Opening this endpoint marks NEW alerts as SEEN (badge clears).
 */
export async function getSecurityAlerts() {
  return apiRequest('/admin/security-alerts');
}

/**
 * Get count of NEW alerts for the notification badge.
 * Badge counts alerts with status=NEW only.
 */
export async function getNewAlertCount() {
  return apiRequest('/admin/alerts/new-count');
}

/**
 * Admin explicitly reviews an alert (SEEN → REVIEWED).
 */
export async function reviewAlert(alertId) {
  return apiRequest(`/admin/alerts/${alertId}/review`, { method: 'POST' });
}

/**
 * Admin resolves/closes an alert (REVIEWED → RESOLVED).
 */
export async function resolveAlert(alertId) {
  return apiRequest(`/admin/alerts/${alertId}/resolve`, { method: 'POST' });
}

/**
 * Get list of all users (admin only).
 * @param {boolean} [includeDeleted=false] - If true, include soft-deleted users in the list.
 */
export async function getUsers(includeDeleted = false) {
  const q = includeDeleted ? '?include_deleted=true' : '';
  return apiRequest(`/admin/users${q}`);
}

/**
 * Suspend a user. Suspended users cannot login.
 */
export async function suspendUser(userId) {
  return apiRequest(`/admin/users/${userId}/suspend`, { method: 'POST' });
}

/**
 * Activate a suspended user.
 */
export async function activateUser(userId) {
  return apiRequest(`/admin/users/${userId}/activate`, { method: 'POST' });
}

/**
 * Assign role (user or admin).
 */
export async function assignUserRole(userId, role) {
  return apiRequest(`/admin/users/${userId}/role`, {
    method: 'POST',
    body: JSON.stringify({ role }),
  });
}

/**
 * Soft-delete a user (admin only). User cannot login; audit trail preserved.
 */
export async function deleteUser(userId) {
  return apiRequest(`/admin/users/${userId}/delete`, { method: 'POST' });
}

/**
 * Restore a soft-deleted user (admin only).
 */
export async function restoreUser(userId) {
  return apiRequest(`/admin/users/${userId}/restore`, { method: 'POST' });
}

/**
 * Get all access requests (admin view).
 */
export async function getAdminAccessRequests(status = null) {
  const q = status ? `?status=${status}` : '';
  return apiRequest(`/admin/access-requests${q}`);
}

/**
 * Admin approve sharing request.
 */
export async function adminApproveAccess(requestId, expiryHours = 24) {
  return apiRequest(`/admin/access-requests/${requestId}/approve`, {
    method: 'POST',
    body: JSON.stringify({ expiry_hours: expiryHours }),
  });
}

/**
 * Admin revoke access.
 */
export async function adminRevokeAccess(requestId) {
  return apiRequest(`/admin/access-requests/${requestId}/revoke`, { method: 'POST' });
}

/**
 * Admin extend access expiry.
 */
export async function adminExtendAccess(requestId, extensionHours = 24) {
  return apiRequest(`/admin/access-requests/${requestId}/extend`, {
    method: 'POST',
    body: JSON.stringify({ extension_hours: extensionHours }),
  });
}


// ── Admin File Management ────────────────────────────────────────

/**
 * Get list of all files with safe metadata only (admin view).
 * EXCLUDES: iv, salt, hash, storage_path — admin cannot decrypt.
 */
export async function getAdminFiles(search = '', sortBy = 'uploaded_at', order = 'desc', limit = 50, offset = 0) {
  const params = new URLSearchParams();
  if (search) params.append('search', search);
  if (sortBy) params.append('sort_by', sortBy);
  if (order) params.append('order', order);
  params.append('limit', String(limit));
  params.append('offset', String(offset));
  return apiRequest(`/admin/files?${params.toString()}`);
}

/**
 * Get total file count for pagination.
 */
export async function getAdminFilesCount(search = '') {
  const params = search ? `?search=${encodeURIComponent(search)}` : '';
  return apiRequest(`/admin/files/count${params}`);
}

/**
 * Schedule a file for deletion with grace period.
 */
export async function scheduleFileDelete(fileId, reason, gracePeriodDays = 2) {
  return apiRequest(`/admin/files/${fileId}/schedule-delete`, {
    method: 'POST',
    body: JSON.stringify({ reason, grace_period_days: gracePeriodDays }),
  });
}

/**
 * Cancel a scheduled file deletion.
 */
export async function cancelFileDelete(fileId) {
  return apiRequest(`/admin/files/${fileId}/cancel-delete`, { method: 'POST' });
}

/**
 * Force delete a file after grace period has expired.
 */
export async function forceDeleteFile(fileId) {
  return apiRequest(`/admin/files/${fileId}/force-delete`, { method: 'POST' });
}
