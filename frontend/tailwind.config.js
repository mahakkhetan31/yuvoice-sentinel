/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        sentinel: {
          bg: '#F7F8F6',
          card: '#FFFFFF',
          text: '#252B33',
          muted: '#78818C',
          blue: '#6689B7',
          sage: '#8BAE9A',
          lavender: '#B6A8D8',
          blueLight: '#EDF3F9',
          greenLight: '#EDF5EF',
          border: '#E8EBE8',
        },
      },
      fontFamily: {
        sans: ['Inter', '-apple-system', 'BlinkMacSystemFont', '"Segoe UI"', 'Roboto', 'sans-serif'],
      },
    },
  },
  plugins: [],
}
