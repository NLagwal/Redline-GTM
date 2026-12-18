import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    "./lib/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        ink: {
          DEFAULT: "#1b1713",
          950: "#100d0a",
          900: "#14110e",
          800: "#241e18",
          700: "#332a22",
          600: "#4a3e32",
          500: "#625446",
          400: "#756857",
          300: "#b8ad9b",
          200: "#d8cfc0",
          100: "#ece6dc",
        },
        paper: {
          DEFAULT: "#f4efe4",
          50: "#fbf8f1",
          100: "#f7f2e8",
          200: "#ebe2d2",
          300: "#dbcdb6",
          400: "#c4b297",
          500: "#a8947a",
        },
        redline: {
          DEFAULT: "#b3261e",
          dark: "#7f1a15",
          bright: "#d64032",
          light: "#f0b3ad",
          wash: "#f7e6e2",
        },
        ochre: {
          DEFAULT: "#8a5a12",
          dark: "#5f3d09",
          light: "#f2e2c2",
        },
        moss: {
          DEFAULT: "#2f5d46",
          dark: "#1f4030",
          light: "#dcebe2",
        },
      },
      fontFamily: {
        display: [
          '"Iowan Old Style"',
          '"Palatino Linotype"',
          "Palatino",
          '"Book Antiqua"',
          "Georgia",
          "serif",
        ],
        sans: [
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          '"Segoe UI"',
          "Roboto",
          '"Helvetica Neue"',
          "Arial",
          "sans-serif",
        ],
        mono: [
          '"SFMono-Regular"',
          "Menlo",
          "Monaco",
          "Consolas",
          '"Liberation Mono"',
          "monospace",
        ],
      },
      boxShadow: {
        stamp: "3px 3px 0 0 #1b1713",
        "stamp-sm": "2px 2px 0 0 #1b1713",
        "stamp-red": "3px 3px 0 0 #7f1a15",
        paper: "0 1px 2px rgba(27, 23, 19, 0.06), 0 8px 24px rgba(27, 23, 19, 0.05)",
      },
    },
  },
  plugins: [],
};

export default config;
