import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        // Calm Tech Palette
        sage: {
          50: "#F5F8F5",
          100: "#E3EBE3",
          200: "#C5D6C5",
          300: "#9EBA9E",
          400: "#7A9A7A",
          500: "#6A8D73",
          600: "#4A6B52",
          700: "#3A5440",
          800: "#2F4334",
          900: "#28372C",
        },
        sand: {
          50: "#FAFAF7",
          100: "#F5F5F0",
          200: "#E8E8E0",
          300: "#D4D4C8",
          400: "#B8B8A8",
          500: "#9A9A88",
          600: "#7A7A6A",
          700: "#5C5C50",
          800: "#4A4A40",
          900: "#3D3D35",
        },
        slate: {
          50: "#F8FAFC",
          100: "#F1F5F9",
          200: "#E2E8F0",
          300: "#CBD5E1",
          400: "#94A3B8",
          500: "#64748B",
          600: "#475569",
          700: "#334155",
          800: "#1E293B",
          900: "#0F172A",
        },
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
      },
      spacing: {
        "18": "4.5rem",
        "22": "5.5rem",
      },
    },
  },
  plugins: [],
};

export default config;