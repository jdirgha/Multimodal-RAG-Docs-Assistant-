import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        background: "var(--background)",
        foreground: "var(--foreground)",
        muted: "var(--muted)",
        border: "var(--border)",
        accent: "var(--accent)",
        "accent-deep": "var(--accent-deep)",
        "accent-soft": "var(--accent-soft)",
        ink: "var(--ink)",
        highlight: "var(--highlight)",
        amber: "var(--amber)",
        "amber-soft": "var(--amber-soft)",
        danger: "var(--danger)",
        surface: "var(--surface)",
      },
      fontFamily: {
        display: ["var(--font-display)", "Georgia", "serif"],
        sans: ["var(--font-sans)", "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ["var(--mono)"],
      },
      maxWidth: {
        chat: "720px",
      },
      minHeight: {
        touch: "44px",
      },
      borderRadius: {
        "2.5xl": "1.75rem",
      },
      boxShadow: {
        soft: "0 18px 50px -28px rgba(20, 32, 28, 0.35)",
      },
    },
  },
  plugins: [],
};
export default config;
