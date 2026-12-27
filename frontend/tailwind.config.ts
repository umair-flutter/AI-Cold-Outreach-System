import type { Config } from "tailwindcss";
export default {
  content: ["./src/**/*.{ts,tsx}"],
  theme: { extend: { colors: { brand: { 50: "#eef4ff", 100: "#dbe7ff", 500: "#3b6ef5", 600: "#2955e0", 700: "#1f43b8" } } } },
  plugins: [],
} satisfies Config;
