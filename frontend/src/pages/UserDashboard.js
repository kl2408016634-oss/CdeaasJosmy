/**
 * User Dashboard — Premium SaaS UI (aligned with AdminDashboard)
 *
 * Security (viva): user-safe metrics only; no audit logs / system-wide details.
 */

import React, { useState, useEffect, useMemo, useRef, useLayoutEffect } from 'react';
import {
  getUserStats, listAllFiles, createAccessRequest,
  getNotifications, markNotificationRead, markAllNotificationsRead,
  getPendingAccessCount, getMyApprovedFiles,
  requestOTP, verifyOTP, downloadApprovedFile, getApprovedFileMetadata,
  logClientDecryptComplete,
} from '../services/api';
import { decryptFile } from '../services/encryption';
import { formatRelative } from '../utils/time';

function UserActivityChart({ title, values, labels, stroke, fillStart, fillEnd }) {
  const lineRef = useRef(null);
  const [lineLen, setLineLen] = useState(800);
  const width = 560;
  const height = 132;
  const padX = 14;
  const padTop = 12;
  const padBottom = 24;
  const max = Math.max(...values, 1);
  const drawHeight = height - padTop - padBottom;
  const step = (width - padX * 2) / Math.max(values.length - 1, 1);
  const points = values.map((v, i) => {
    const x = padX + i * step;
    const y = padTop + drawHeight - (v / max) * drawHeight;
    return { x, y };
  });
  const linePath = points.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x} ${p.y}`).join(' ');
  const areaPath = `${linePath} L ${points[points.length - 1].x} ${height - padBottom} L ${points[0].x} ${height - padBottom} Z`;
  const gradId = `user-grad-${title.replace(/\s+/g, '-').toLowerCase()}`;

  useLayoutEffect(() => {
    const el = lineRef.current;
    if (el && typeof el.getTotalLength === 'function') {
      const L = el.getTotalLength();
      if (L > 0) setLineLen(L);
    }
  }, [linePath]);

  return (
    <div style={st.trendBlock}>
      <div style={st.trendHead}>
        <span className="trendName" style={st.trendName}>{title}</span>
        <span style={st.trendTotal}>{values.reduce((a, b) => a + b, 0)}</span>
      </div>
      <div className="premium-chart-box">
        <svg viewBox={`0 0 ${width} ${height}`} style={st.chartSvg}>
          <defs>
            <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={fillStart} />
              <stop offset="50%" stopColor={fillStart} stopOpacity={0.4} />
              <stop offset="100%" stopColor={fillEnd} stopOpacity={0.06} />
            </linearGradient>
          </defs>
          <path className="premium-chart-area" d={areaPath} fill={`url(#${gradId})`} />
          <path
            ref={lineRef}
            className="premium-chart-line"
            d={linePath}
            fill="none"
            stroke={stroke}
            strokeWidth="2.75"
            strokeLinecap="round"
            strokeLinejoin="round"
            style={{ ['--chart-line-len']: lineLen }}
          />
        </svg>
        <div style={st.xLabels}>
          {labels.map((label, i) => (
            <span key={`${title}-${i}`}>{label}</span>
          ))}
        </div>
      </div>
    </div>
  );
}

function NotifRowIcon({ type }) {
  const wrap = { width: 36, height: 36, borderRadius: 10, display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0, background: 'var(--surface-85)', border: '1px solid var(--border)', color: 'var(--blue)' };
  if (type === 'ACCESS_APPROVED' || type === 'ACCESS_REJECTED' || type === 'ACCESS_REQUESTED') {
    return (
      <div style={wrap} aria-hidden>
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><path d="M23 21v-2a4 4 0 0 0-3-3.87" /><path d="M16 3.13a4 4 0 0 1 0 7.75" /></svg>
      </div>
    );
  }
  if (type === 'FILE_SHARED' || type === 'FILE_UPLOADED') {
    return (
      <div style={wrap} aria-hidden>
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><polyline points="14 2 14 8 20 8" /></svg>
      </div>
    );
  }
  return (
    <div style={wrap} aria-hidden>
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" /><path d="M13.73 21a2 2 0 0 1-3.46 0" /></svg>
    </div>
  );
}

const udIconFile = <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><polyline points="14 2 14 8 20 8" /></svg>;
const udIconDec = <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><rect x="3" y="11" width="18" height="11" rx="2" /><path d="M7 11V7a5 5 0 0 1 9.9-1" /></svg>;
const udIconClock = <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="10" /><polyline points="12 6 12 12 16 14" /></svg>;
const udIconShield = <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /></svg>;

function UserDashboard({ onNavigate, onDecryptRequest }) {
  const [stats, setStats] = useState(null);
  const [allFiles, setAllFiles] = useState([]);
  const [filesLoading, setFilesLoading] = useState(true);
  const [notifications, setNotifications] = useState([]);
  const [notifsLoading, setNotifsLoading] = useState(true);
  const [pendingIn, setPendingIn] = useState(0);
  const [pendingOut, setPendingOut] = useState(0);
  const [requestModal, setRequestModal] = useState(null);
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState(null);

  const [approvedFiles, setApprovedFiles] = useState([]);
  const [approvedLoading, setApprovedLoading] = useState(true);

  const [sharedDecrypt, setSharedDecrypt] = useState(null);
  const [sdStep, setSdStep] = useState('otp');
  const [sdOtpRequested, setSdOtpRequested] = useState(false);
  const [sdOtpCode, setSdOtpCode] = useState('');
  const [sdOtpMsg, setSdOtpMsg] = useState('');
  const [sdOtpLoading, setSdOtpLoading] = useState(false);
  const [sdPassword, setSdPassword] = useState('');
  const [sdShowPw, setSdShowPw] = useState(false);
  const [sdStatus, setSdStatus] = useState('idle');
  const [sdMsg, setSdMsg] = useState('');

  useEffect(() => {
    getUserStats()
      .then(setStats)
      .catch(() => setStats({ total_files: 0, total_encryptions: 0, total_decryptions: 0, total_otp_verified: 0, failed_otp_attempts: 0 }));
    loadAllFiles();
    loadNotifications();
    loadPendingCounts();
    loadApprovedFiles();
  }, []);

  const loadAllFiles = async () => {
    setFilesLoading(true);
    try {
      const data = await listAllFiles();
      setAllFiles(data || []);
    } catch { setAllFiles([]); }
    finally { setFilesLoading(false); }
  };

  const loadNotifications = async () => {
    setNotifsLoading(true);
    try {
      const data = await getNotifications();
      setNotifications(data || []);
    } catch { setNotifications([]); }
    finally { setNotifsLoading(false); }
  };

  const loadPendingCounts = async () => {
    try {
      const data = await getPendingAccessCount();
      setPendingIn(data?.count || 0);
    } catch {}
  };

  const loadApprovedFiles = async () => {
    setApprovedLoading(true);
    try {
      const data = await getMyApprovedFiles();
      setApprovedFiles(data || []);
    } catch { setApprovedFiles([]); }
    finally { setApprovedLoading(false); }
  };

  useEffect(() => {
    const outgoing = allFiles.filter(f => !f.is_owner && f.access_status === 'PENDING').length;
    setPendingOut(outgoing);
  }, [allFiles]);

  const handleRequestAccess = async () => {
    if (!requestModal) return;
    setSubmitting(true);
    try {
      await createAccessRequest(requestModal.id, reason);
      setFeedback({ type: 'success', msg: `Access request sent to ${requestModal.owner_email}` });
      setRequestModal(null);
      setReason('');
      loadAllFiles();
      loadPendingCounts();
    } catch (err) {
      setFeedback({ type: 'error', msg: err.message || 'Failed to send request' });
    } finally {
      setSubmitting(false);
      setTimeout(() => setFeedback(null), 4000);
    }
  };

  const handleMarkAllRead = async () => {
    try {
      await markAllNotificationsRead();
      setNotifications(prev => prev.map(n => ({ ...n, is_read: true })));
    } catch {}
  };

  const openSharedDecrypt = (file) => {
    setSharedDecrypt(file);
    setSdStep('otp');
    setSdOtpRequested(false);
    setSdOtpCode('');
    setSdOtpMsg('');
    setSdOtpLoading(false);
    setSdPassword('');
    setSdShowPw(false);
    setSdStatus('idle');
    setSdMsg('');
  };

  const handleSdRequestOtp = async () => {
    if (!sharedDecrypt) return;
    setSdOtpLoading(true);
    setSdOtpMsg('');
    try {
      const res = await requestOTP(sharedDecrypt.file_id);
      setSdOtpRequested(true);
      setSdOtpMsg(res.message || 'OTP sent to your email.');
    } catch (err) {
      setSdOtpMsg(err.message || 'Failed to send OTP.');
    } finally {
      setSdOtpLoading(false);
    }
  };

  const handleSdVerifyOtp = async () => {
    if (!sharedDecrypt || !sdOtpCode) return;
    setSdOtpLoading(true);
    try {
      await verifyOTP(sharedDecrypt.file_id, sdOtpCode);
      setSdStep('password');
      setSdOtpMsg('');
    } catch (err) {
      setSdOtpMsg(err.message || 'Invalid OTP. Try again.');
    } finally {
      setSdOtpLoading(false);
    }
  };

  const handleSdDecrypt = async () => {
    if (!sharedDecrypt || !sdPassword) return;
    setSdStatus('decrypting');
    setSdMsg('');
    try {
      const meta = await getApprovedFileMetadata(sharedDecrypt.file_id);
      const encryptedBuffer = await downloadApprovedFile(sharedDecrypt.file_id);
      const decryptedData = await decryptFile(encryptedBuffer, sdPassword, meta.iv, meta.salt, 256, meta.pbkdf2_iterations || 100000);
      const decryptedBlob = new Blob([decryptedData]);
      const url = URL.createObjectURL(decryptedBlob);
      const a = document.createElement('a');
      a.href = url;
      a.download = sharedDecrypt.file_name || 'decrypted-file';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      setSdStatus('success');
      setSdMsg('File decrypted and downloaded successfully.');
      try {
        await logClientDecryptComplete(sharedDecrypt.file_id, 'shared');
      } catch {
        /* audit best-effort */
      }
    } catch (err) {
      setSdStatus('error');
      setSdMsg(err.message || 'Decryption failed. Check your password.');
    }
  };

  const formatSize = (bytes) => {
    if (!bytes) return '0 B';
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1048576) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / 1048576).toFixed(2) + ' MB';
  };

  const statusConfig = {
    PENDING: { bg: 'var(--yellow-muted)', color: 'var(--yellow)', label: 'Pending', tooltip: 'Your request is waiting for the file owner to review.' },
    APPROVED: { bg: 'var(--green-muted)', color: 'var(--green)', label: 'Approved', tooltip: 'Access granted — you can download the encrypted file.' },
    REJECTED: { bg: 'rgba(239,68,68,0.12)', color: 'var(--red)', label: 'Rejected', tooltip: 'The file owner has denied your access request.' },
  };

  const unreadNotifs = notifications.filter(n => !n.is_read).length;

  const getCountdown = (expiryStr) => {
    if (!expiryStr) return null;
    const diff = new Date(expiryStr) - new Date();
    if (diff <= 0) return { label: 'Expired', expired: true };
    const hrs = Math.floor(diff / 3600000);
    const mins = Math.floor((diff % 3600000) / 60000);
    if (hrs > 0) return { label: `${hrs}h ${mins}m`, expired: false };
    return { label: `${mins}m`, expired: false };
  };

  const { days, notifCounts } = useMemo(() => {
    const names = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
    const dayKeys = [];
    const labelList = [];
    for (let i = 6; i >= 0; i--) {
      const d = new Date();
      d.setHours(0, 0, 0, 0);
      d.setDate(d.getDate() - i);
      dayKeys.push(d.getTime());
      labelList.push(names[d.getDay()]);
    }
    const counts = dayKeys.map(() => 0);
    for (const n of notifications) {
      if (!n.created_at) continue;
      const nd = new Date(n.created_at);
      nd.setHours(0, 0, 0, 0);
      const t = nd.getTime();
      const idx = dayKeys.indexOf(t);
      if (idx >= 0) counts[idx] += 1;
    }
    return { days: labelList, notifCounts: counts };
  }, [notifications]);

  const failedOtp = stats?.failed_otp_attempts ?? 0;
  let riskLevel = 'low';
  if (failedOtp > 5) riskLevel = 'high';
  else if (failedOtp > 0) riskLevel = 'medium';

  return (
    <div className="admin-page-shell admin-dashboard-shell admin-dashboard-premium" style={st.shell}>
      <div style={st.toolbar} className="admin-dash-fade-up">
        <div>
          <h2 className="user-premium-page-title" style={{ margin: '0 0 6px', fontSize: 26, fontWeight: 800, letterSpacing: '-0.03em' }}>Security Dashboard</h2>
          <p style={st.toolbarHint}>Your personal encryption workspace · Read-only monitoring</p>
        </div>
        <span className="risk-level-badge risk-level-badge--low" style={{ textTransform: 'uppercase', letterSpacing: '0.06em', fontSize: 11 }}>
          End-to-end encrypted
        </span>
      </div>

      <div style={st.statsRow} className="admin-dash-fade-up admin-dash-delay-1">
        <div className="premium-stat-card">
          <div className="premium-stat-icon">{udIconFile}</div>
          <div style={st.statValue}>{stats?.total_files ?? '—'}</div>
          <div style={st.statLabel}>Encrypted files</div>
          <span className="premium-stat-trend premium-stat-trend--na">—</span>
        </div>
        <div className="premium-stat-card">
          <div className="premium-stat-icon">{udIconDec}</div>
          <div style={st.statValue}>{stats?.total_decryptions ?? '—'}</div>
          <div style={st.statLabel}>Decryptions</div>
          <span className="premium-stat-trend premium-stat-trend--na">—</span>
        </div>
        <div className="premium-stat-card">
          <div className="premium-stat-icon">{udIconClock}</div>
          <div style={st.statValue}>{`${pendingIn} / ${pendingOut}`}</div>
          <div style={st.statLabel}>Pending in / out</div>
          <span className="premium-stat-trend premium-stat-trend--na">Requests</span>
        </div>
        <div className="premium-stat-card">
          <div className="premium-stat-icon">{udIconShield}</div>
          <div style={st.statValue}>Active</div>
          <div style={st.statLabel}>2FA status</div>
          <span className="premium-stat-trend premium-stat-trend--na">—</span>
        </div>
      </div>

      <div style={st.row1} className="admin-dash-fade-up admin-dash-delay-2 admin-dash-row1">
        <div className="premium-panel">
          <h3 style={st.cardTitle}>
            Your activity <span style={st.cardTitleMuted}>Last 7 days</span>
          </h3>
          <UserActivityChart
            title="Notifications received"
            values={notifCounts}
            labels={days}
            stroke="var(--blue)"
            fillStart="rgba(99,102,241,0.35)"
            fillEnd="rgba(99,102,241,0.04)"
          />
          <p style={{ margin: '12px 0 0', fontSize: 12, color: 'var(--text-muted)', fontWeight: 600, lineHeight: 1.45 }}>
            Based on your in-app notifications only. No system-wide audit data is shown.
          </p>
        </div>

        <div className={`premium-panel premium-panel--compact premium-panel--security-${riskLevel === 'high' ? 'high' : riskLevel === 'medium' ? 'medium' : 'low'}`}>
          <h3 style={st.cardTitle}>Workspace summary</h3>
          <div style={st.summaryList}>
            <div style={st.summaryRow}>
              <span style={st.summaryKey}>Pending inbound</span>
              <strong style={st.summaryVal}>{pendingIn}</strong>
            </div>
            <div style={st.summaryRow}>
              <span style={st.summaryKey}>Pending outgoing</span>
              <strong style={st.summaryVal}>{pendingOut}</strong>
            </div>
            <div style={st.summaryRow}>
              <span style={st.summaryKey}>Failed OTP (session)</span>
              <strong style={{ ...st.summaryVal, color: failedOtp > 5 ? 'var(--red)' : 'var(--text-primary)' }}>{failedOtp}</strong>
            </div>
          </div>
        </div>
      </div>

      <div style={st.rowNotif} className="admin-dash-fade-up admin-dash-delay-2">
        <div className="premium-panel user-dash-notifications-panel" style={{ marginBottom: 32 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12, marginBottom: 22 }}>
            <h3 style={{ ...st.cardTitle, marginBottom: 0 }}>Notifications</h3>
            {unreadNotifs > 0 ? (
              <button type="button" onClick={handleMarkAllRead} style={st.refreshBtn} className="admin-dash-btn-premium">
                Mark all as read
              </button>
            ) : null}
          </div>
          <div className="user-notif-feed">
            {notifsLoading ? (
              <div style={{ textAlign: 'center', padding: 28, color: 'var(--text-muted)', fontSize: 13, fontWeight: 600 }}>Loading…</div>
            ) : notifications.length === 0 ? (
              <div style={st.emptyAct}>
                <div style={{ fontWeight: 800, color: 'var(--text-primary)', marginBottom: 6 }}>No notifications yet</div>
                <div style={{ fontSize: 13, color: 'var(--text-secondary)', fontWeight: 500 }}>You&apos;ll see updates here.</div>
              </div>
            ) : (
              notifications.slice(0, 12).map((n) => {
                const text = [n.title, n.message].filter(Boolean).join(' — ') || 'Update';
                return (
                  <div
                    key={n.id}
                    className="user-notif-row"
                    style={{
                      display: 'flex',
                      gap: 14,
                      alignItems: 'flex-start',
                      padding: '14px 0',
                      borderBottom: '1px solid var(--border)',
                      opacity: n.is_read ? 0.92 : 1,
                    }}
                  >
                    <NotifRowIcon type={n.type} />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--text-body)', lineHeight: 1.45 }}>{text}</div>
                      <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-muted)', marginTop: 6 }}>{n.created_at ? formatRelative(n.created_at) : ''}</div>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>

      <div style={st.row2} className="admin-dash-fade-up admin-dash-delay-3 admin-dash-row2">
        {!approvedLoading && approvedFiles.length > 0 && (
          <div className="premium-panel">
            <h3 style={st.cardTitle}>Shared with you</h3>
            <p style={{ margin: '0 0 18px', fontSize: 12, color: 'var(--text-muted)', fontWeight: 600 }}>OTP verification required before each decryption.</p>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(240px, 1fr))', gap: 12 }}>
              {approvedFiles.map((af) => {
                const cd = getCountdown(af.expiry_time);
                const isExpired = cd?.expired;
                return (
                  <div key={af.request_id} style={st.subCard}>
                    <div style={{ fontWeight: 700, color: 'var(--text-primary)', fontSize: 13, marginBottom: 4 }}>{af.file_name}</div>
                    <div style={{ fontSize: 11, color: 'var(--text-muted)', marginBottom: 10 }}>{af.owner_name || af.owner_email} · {formatSize(af.file_size)}</div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span style={{ fontSize: 10, fontWeight: 700, color: 'var(--blue)', textTransform: 'uppercase' }}>{af.encryption_algorithm}</span>
                      {isExpired ? (
                        <span style={{ fontSize: 12, color: 'var(--red)', fontWeight: 700 }}>Expired</span>
                      ) : (
                        <button type="button" onClick={() => openSharedDecrypt(af)} className="btn-primary" style={st.decryptBtn}>Decrypt</button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        <div
          className="premium-panel"
          style={!approvedLoading && approvedFiles.length === 0 ? { gridColumn: '1 / -1' } : undefined}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 22, flexWrap: 'wrap', gap: 12 }}>
            <h3 style={{ ...st.cardTitle, marginBottom: 0 }}>Recent encrypted files</h3>
            <button type="button" onClick={() => onNavigate('all-files')} style={st.refreshBtn} className="admin-dash-btn-premium">View all</button>
          </div>
          <p style={{ margin: '0 0 16px', fontSize: 12, color: 'var(--text-muted)', fontWeight: 600 }}>Metadata only — content stays encrypted.</p>
          {filesLoading ? (
            <div style={{ textAlign: 'center', padding: 32, color: 'var(--text-muted)' }}>Loading files…</div>
          ) : allFiles.length === 0 ? (
            <div style={st.emptyAct}>No encrypted files yet.</div>
          ) : (
            <div style={{ border: '1px solid var(--border)', borderRadius: 14, overflow: 'hidden' }}>
              {allFiles.slice(0, 8).map((file, idx) => {
                const isOwner = file.is_owner;
                const statusInfo = isOwner
                  ? { bg: 'var(--blue-muted)', color: 'var(--blue)', label: 'Owner', tooltip: 'You own this file.' }
                  : (statusConfig[file.access_status] || { bg: 'var(--bg-subtle)', color: 'var(--text-secondary)', label: 'No Access', tooltip: 'Not requested.' });
                return (
                  <div
                    key={file.id}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 12,
                      padding: '12px 14px',
                      borderBottom: idx < 7 ? '1px solid var(--border)' : 'none',
                      background: idx % 2 === 0 ? 'transparent' : 'var(--surface-85)',
                    }}
                  >
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--text-primary)' }}>{file.original_filename}</div>
                      <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 2 }}>
                        {isOwner ? 'You' : (file.owner_name || file.owner_email)} · {formatSize(file.file_size)} · {file.encryption_algorithm}
                      </div>
                    </div>
                    <span style={{ fontSize: 10, fontWeight: 700, padding: '4px 8px', borderRadius: 8, background: statusInfo.bg, color: statusInfo.color }} title={statusInfo.tooltip}>{statusInfo.label}</span>
                    <div style={{ flexShrink: 0 }}>
                      {isOwner ? (
                        <button type="button" onClick={() => onDecryptRequest && onDecryptRequest(file.id)} className="btn-primary" style={st.decryptBtn}>Decrypt</button>
                      ) : file.access_status === 'PENDING' ? (
                        <span style={{ fontSize: 12, color: 'var(--yellow)', fontWeight: 600 }}>Pending…</span>
                      ) : file.access_status === 'APPROVED' ? (
                        <span style={{ fontSize: 12, color: 'var(--green)', fontWeight: 600 }}>Approved</span>
                      ) : file.access_status === 'REJECTED' ? (
                        <span style={{ fontSize: 12, color: 'var(--red)' }}>Rejected</span>
                      ) : (
                        <button type="button" onClick={() => setRequestModal(file)} className="admin-dash-btn-premium" style={{ ...st.refreshBtn, borderColor: 'var(--green)', color: 'var(--green)' }}>Request</button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      <div style={st.policy} className="admin-dash-fade-up admin-dash-delay-3 premium-panel-inset">
        <div style={st.policyHead}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--blue)" strokeWidth="2"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" /><line x1="12" y1="9" x2="12" y2="13" /><line x1="12" y1="17" x2="12.01" y2="17" /></svg>
          <strong>Password safety</strong>
        </div>
        <span style={st.policyText}>
          Encryption keys are derived from your password and never stored. If you lose your password, files <strong>cannot be recovered</strong>.
        </span>
      </div>

      <div style={{ ...st.policy, marginTop: 12 }} className="admin-dash-fade-up admin-dash-delay-3 premium-panel-inset">
        <div style={st.policyHead}>
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--yellow)" strokeWidth="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /></svg>
          <strong>Access expiry and local files</strong>
        </div>
        <span style={st.policyText}>
          Approved access windows only limit <strong>server-side</strong> download of the encrypted blob. A plaintext file already saved on your device stays there — protecting it is your responsibility.
        </span>
      </div>

      {requestModal && (
        <div style={st.overlay} onClick={() => setRequestModal(null)}>
          <div style={st.modal} onClick={e => e.stopPropagation()}>
            <h3 style={st.modalH}>Request File Access</h3>
            <p style={st.modalP}>The file owner will review your request. Even if approved, only the <strong>encrypted</strong> file can be downloaded.</p>
            <div style={st.modalFile}>
              <div style={{ fontWeight: 600, fontSize: 14, color: 'var(--text-primary)' }}>{requestModal.original_filename}</div>
              <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>Owner: {requestModal.owner_email} · {formatSize(requestModal.file_size)}</div>
            </div>
            <label style={st.fLabel}>Reason (optional)</label>
            <textarea value={reason} onChange={e => setReason(e.target.value)} placeholder="Why do you need access?" style={st.fInput} rows={3} />
            <div style={st.modalBtns}>
              <button type="button" onClick={() => setRequestModal(null)} style={st.cancelBtn}>Cancel</button>
              <button type="button" onClick={handleRequestAccess} disabled={submitting} className="btn-primary" style={st.goBtn}>{submitting ? 'Sending…' : 'Send Request'}</button>
            </div>
          </div>
        </div>
      )}

      {sharedDecrypt && (
        <div style={st.overlay} onClick={() => setSharedDecrypt(null)}>
          <div style={st.modal} onClick={e => e.stopPropagation()}>
            <h3 style={st.modalH}>Decrypt Shared File</h3>
            <p style={st.modalP}>Step-up verification required. OTP will be sent to your email.</p>
            <div style={st.modalFile}>
              <div style={{ fontWeight: 600, fontSize: 14, color: 'var(--text-primary)' }}>{sharedDecrypt.file_name}</div>
              <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>Owner: {sharedDecrypt.owner_email} · {formatSize(sharedDecrypt.file_size)}</div>
            </div>

            {sdStep === 'otp' && (
              <div>
                {!sdOtpRequested ? (
                  <div style={{ textAlign: 'center', padding: '12px 0' }}>
                    <p style={{ fontSize: 13, color: 'var(--text-secondary)', marginBottom: 12 }}>Verify your identity before decryption.</p>
                    <button type="button" onClick={handleSdRequestOtp} disabled={sdOtpLoading} className="btn-primary" style={st.goBtn}>{sdOtpLoading ? 'Sending…' : 'Send OTP to My Email'}</button>
                  </div>
                ) : (
                  <div>
                    {sdOtpMsg && <div style={st.otpInfo}>{sdOtpMsg}</div>}
                    <label style={st.fLabel}>Enter 6-digit OTP</label>
                    <input type="text" value={sdOtpCode} onChange={e => setSdOtpCode(e.target.value.replace(/\D/g, '').slice(0, 6))} placeholder="000000" maxLength={6} style={{ ...st.fInput, fontFamily: 'monospace', fontSize: 20, letterSpacing: 6, textAlign: 'center', padding: 12, height: 48 }} />
                    <div style={st.modalBtns}>
                      <button type="button" onClick={() => setSharedDecrypt(null)} style={st.cancelBtn}>Cancel</button>
                      <button type="button" onClick={handleSdVerifyOtp} disabled={sdOtpCode.length < 6 || sdOtpLoading} className="btn-primary" style={st.goBtn}>{sdOtpLoading ? 'Verifying…' : 'Verify OTP'}</button>
                    </div>
                  </div>
                )}
              </div>
            )}

            {sdStep === 'password' && (
              <div>
                <div style={{ fontSize: 12, color: 'var(--green)', marginBottom: 10, padding: '6px 10px', background: 'var(--green-muted)', borderRadius: 8, fontWeight: 600 }}>✓ OTP verified. Enter encryption password.</div>
                <p style={{ fontSize: 12, color: 'var(--text-secondary)', lineHeight: 1.45, margin: '0 0 10px', padding: '8px 10px', borderRadius: 8, border: '1px solid rgba(245,158,11,0.3)', background: 'rgba(245,158,11,0.06)' }}>
                  After decryption, the file is saved locally like any download. Server access expiry does not remove that copy.
                </p>
                <label style={st.fLabel}>Encryption Password</label>
                <div style={{ position: 'relative' }}>
                  <input type={sdShowPw ? 'text' : 'password'} value={sdPassword} onChange={e => setSdPassword(e.target.value)} placeholder="Password used to encrypt this file" style={{ ...st.fInput, paddingRight: 40, height: 42 }} />
                  <button type="button" onClick={() => setSdShowPw(!sdShowPw)} style={{ position: 'absolute', right: 8, top: '50%', transform: 'translateY(-50%)', background: 'none', border: 'none', cursor: 'pointer', fontSize: 12, color: 'var(--text-muted)' }}>{sdShowPw ? 'Hide' : 'Show'}</button>
                </div>
                {sdMsg && <div style={{ fontSize: 12, marginTop: 8, padding: '6px 10px', borderRadius: 8, color: sdStatus === 'success' ? 'var(--green)' : 'var(--red)', background: sdStatus === 'success' ? 'var(--green-muted)' : 'rgba(239,68,68,0.12)' }}>{sdMsg}</div>}
                <div style={st.modalBtns}>
                  <button type="button" onClick={() => setSharedDecrypt(null)} style={st.cancelBtn}>Cancel</button>
                  <button type="button" onClick={handleSdDecrypt} disabled={!sdPassword || sdStatus === 'decrypting'} className="btn-primary" style={st.goBtn}>{sdStatus === 'decrypting' ? 'Decrypting…' : 'Decrypt & Download'}</button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {feedback && (
        <div style={{ position: 'fixed', bottom: 24, right: 24, background: feedback.type === 'success' ? 'var(--green)' : 'var(--red)', color: '#fff', padding: '10px 20px', borderRadius: 10, fontSize: 13, fontWeight: 600, boxShadow: 'var(--shadow-lg)', zIndex: 999 }}>{feedback.msg}</div>
      )}
    </div>
  );
}

const st = {
  shell: { maxWidth: 1600, margin: '0 auto', padding: '0 0 8px', background: 'transparent' },
  toolbar: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    flexWrap: 'wrap',
    gap: 16,
    marginBottom: 32,
  },
  toolbarHint: { margin: 0, fontSize: 12, fontWeight: 600, color: 'var(--text-muted)' },
  statsRow: {
    display: 'grid',
    gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))',
    gap: 32,
    marginBottom: 32,
  },
  statValue: { fontSize: 36, fontWeight: 800, color: 'var(--text-primary)', letterSpacing: '-0.035em', lineHeight: 1.08 },
  statLabel: { fontSize: 12, fontWeight: 700, color: 'var(--text-muted)', marginTop: 8 },
  row1: {
    display: 'grid',
    gridTemplateColumns: 'minmax(0, 1.45fr) minmax(260px, 0.55fr)',
    gap: 32,
    marginBottom: 0,
    alignItems: 'start',
  },
  rowNotif: { marginTop: 32 },
  row2: {
    display: 'grid',
    gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)',
    gap: 32,
    marginBottom: 32,
    alignItems: 'start',
  },
  cardTitle: { margin: '0 0 22px', fontSize: 19, fontWeight: 800, color: 'var(--text-primary)', letterSpacing: '0.02em' },
  cardTitleMuted: { fontSize: 12, fontWeight: 700, color: 'var(--text-muted)', marginLeft: 10, letterSpacing: '0.01em' },
  trendBlock: { marginBottom: 20 },
  trendHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 },
  trendName: { fontSize: 13, fontWeight: 700, color: 'var(--text-body)', letterSpacing: '0.01em' },
  trendTotal: { fontSize: 12, color: 'var(--text-muted)', fontWeight: 700 },
  chartSvg: { width: '100%', height: 128, display: 'block' },
  xLabels: { display: 'grid', gridTemplateColumns: 'repeat(7,1fr)', fontSize: 10, color: 'var(--text-muted)', fontWeight: 600, textAlign: 'center', marginTop: 4 },
  summaryList: { flex: 1, display: 'flex', flexDirection: 'column', gap: 0 },
  summaryRow: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '12px 0', borderBottom: '1px solid var(--border)' },
  summaryKey: { fontSize: 13, fontWeight: 600, color: 'var(--text-body)' },
  summaryVal: { fontSize: 15, fontWeight: 800 },
  emptyAct: { textAlign: 'center', padding: '28px 12px', color: 'var(--text-muted)', fontSize: 13, fontWeight: 600 },
  subCard: {
    padding: 14,
    borderRadius: 14,
    border: '1px solid var(--border)',
    background: 'var(--surface-90)',
  },
  decryptBtn: { padding: '6px 14px', borderRadius: 10, border: 'none', fontSize: 12, fontWeight: 700, cursor: 'pointer' },
  refreshBtn: {
    display: 'inline-flex',
    alignItems: 'center',
    gap: 8,
    padding: '10px 16px',
    borderRadius: 12,
    border: '1px solid var(--border)',
    background: 'var(--bg-card)',
    color: 'var(--text-primary)',
    fontSize: 13,
    fontWeight: 600,
    cursor: 'pointer',
    fontFamily: 'inherit',
    boxShadow: 'var(--shadow-sm)',
  },
  policy: { padding: '18px 20px', borderRadius: 16, background: 'var(--bg-elevated)', border: '1px solid var(--border)' },
  policyHead: { display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8, fontSize: 13, fontWeight: 800, color: 'var(--text-primary)' },
  policyText: { fontSize: 13, color: 'var(--text-secondary)', lineHeight: 1.55 },
  overlay: {
    position: 'fixed', top: 0, left: 0, right: 0, bottom: 0,
    background: 'rgba(0,0,0,0.55)', backdropFilter: 'blur(8px)',
    display: 'flex', justifyContent: 'center', alignItems: 'center', zIndex: 1000,
  },
  modal: {
    background: 'var(--bg-card)', borderRadius: 20, padding: 30,
    width: 440, maxWidth: '92vw',
    boxShadow: 'var(--shadow-lg)',
    border: '1px solid var(--border)',
  },
  modalH: { fontSize: 17, fontWeight: 800, color: 'var(--text-primary)', margin: '0 0 4px' },
  modalP: { fontSize: 13, color: 'var(--text-muted)', margin: '0 0 16px', lineHeight: 1.5 },
  modalFile: { padding: '12px 14px', background: 'var(--bg-subtle)', borderRadius: 12, marginBottom: 16, border: '1px solid var(--border)' },
  modalBtns: { display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 12 },
  fLabel: { fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', marginBottom: 5, display: 'block' },
  fInput: {
    width: '100%', padding: '11px 14px', borderRadius: 12,
    border: '1px solid var(--border)', fontSize: 14, resize: 'vertical',
    fontFamily: 'inherit', boxSizing: 'border-box',
    background: 'var(--bg-elevated)', color: 'var(--text-primary)', outline: 'none',
  },
  otpInfo: { fontSize: 12, color: 'var(--blue)', marginBottom: 10, padding: '5px 10px', background: 'var(--blue-muted)', borderRadius: 7 },
  cancelBtn: {
    padding: '10px 20px', borderRadius: 12, border: '1px solid var(--border)',
    background: 'var(--bg-card)', color: 'var(--text-secondary)',
    fontSize: 14, fontWeight: 700, cursor: 'pointer', fontFamily: 'inherit',
  },
  goBtn: {
    padding: '10px 20px', borderRadius: 12, border: 'none',
    background: 'var(--gradient-accent)', color: '#fff', fontSize: 14, fontWeight: 700, cursor: 'pointer',
    boxShadow: 'var(--shadow-md)',
  },
};

export default UserDashboard;
