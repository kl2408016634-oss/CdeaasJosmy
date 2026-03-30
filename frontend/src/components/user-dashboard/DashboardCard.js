import React from 'react';

export function DashboardCard({
  children,
  className = '',
  style,
  hoverLift = true,
  securityLevel,
}) {
  const securityClass =
    securityLevel === 'high'
      ? 'premium-panel--security-high'
      : securityLevel === 'medium'
        ? 'premium-panel--security-medium'
        : securityLevel === 'low'
          ? 'premium-panel--security-low'
          : '';

  const lift = hoverLift
    ? 'hover:-translate-y-0.5 hover:shadow-lg hover:border-indigo-200 dark:hover:border-indigo-500/30'
    : '';

  return (
    <div
      style={style}
      className={`
        premium-panel rounded-2xl border border-gray-200 bg-white p-5 shadow-sm
        transition-all duration-200 ease-in-out
        dark:border-slate-700 dark:bg-slate-800/90 dark:shadow-md dark:shadow-slate-900/20
        ${lift} ${securityClass} ${className}
      `.trim().replace(/\s+/g, ' ')}
    >
      {children}
    </div>
  );
}

export default DashboardCard;
