module.exports = {
  style: {
    postcss: {
      plugins: (existing) => [require('tailwindcss'), ...existing, require('autoprefixer')],
    },
  },
};
