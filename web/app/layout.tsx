import { Providers } from "./providers";
import "./globals.css";

export const metadata = { title: "Twicewrit · Service desk", description: "Every action, verified." };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // the script runs before paint, so the saved theme never flashes; it changes <html> before React hydrates
    <html lang="en" suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: `document.documentElement.dataset.theme = localStorage.getItem("tw-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")` }} /></head>
      <body><Providers>{children}</Providers></body>
    </html>
  );
}
