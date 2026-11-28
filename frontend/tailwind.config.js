/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ground: "#EDEFF2",
        paper: "#FFFFFF",
        ink: "#16202B",
        mute: "#5B6776",
        line: "#D5DAE1",
        brand: { DEFAULT: "#2E3A8C", dark: "#222C6B", soft: "#E6E9F7" },
        amber: { DEFAULT: "#B26F00", soft: "#FCEFD3" },
        ok: { DEFAULT: "#1F7A4D", soft: "#DDF1E6" },
        bad: { DEFAULT: "#B3261E", soft: "#FADEDB" },
      },
      fontFamily: {
        sans: ['"Public Sans Variable"', "system-ui", "sans-serif"],
        serif: ['"Source Serif 4 Variable"', "Georgia", "serif"],
      },
      boxShadow: { lift: "0 1px 0 rgba(22,32,43,.04), 0 8px 24px -12px rgba(22,32,43,.18)" },
    },
  },
  plugins: [],
};
