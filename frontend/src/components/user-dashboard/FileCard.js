import React from 'react';

const fileIcon = (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
    <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
    <polyline points="14 2 14 8 20 8" />
  </svg>
);

export function FileCard({
  variant = 'shared',
  title,
  subtitle,
  metaRight,
  children,
  className = '',
}) {
  if (variant === 'owned') {
    return (
      <div
        className={`
          user-dash-file-row group flex items-center gap-3 rounded-xl px-4 py-3
          transition-all duration-200 ease-in-out
          hover:bg-gray-50 dark:hover:bg-slate-700/30
          ${className}
        `.trim().replace(/\s+/g, ' ')}
      >
        {children}
      </div>
    );
  }

  return (
    <div
      className={`
        user-dash-shared-card group flex flex-col rounded-2xl border border-gray-200 bg-white p-4 shadow-sm
        transition-all duration-200 ease-in-out
        hover:-translate-y-0.5 hover:border-indigo-200 hover:shadow-md
        dark:border-slate-700 dark:bg-slate-800/70 dark:hover:border-indigo-500/40 dark:hover:shadow-lg dark:hover:shadow-slate-900/30
        ${className}
      `.trim().replace(/\s+/g, ' ')}
    >
      <div className="flex items-start gap-3">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-600 transition-transform duration-200 group-hover:scale-105 dark:bg-blue-500/10 dark:text-blue-400">
          {fileIcon}
        </div>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[13px] font-bold text-gray-900 dark:text-slate-100">{title}</div>
          <div className="mt-0.5 truncate text-[11px] font-medium text-gray-500 dark:text-slate-400">{subtitle}</div>
        </div>
      </div>
      <div className="mt-3 flex items-center justify-end gap-2">{metaRight}</div>
    </div>
  );
}

export default FileCard;
