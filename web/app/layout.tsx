import { Providers } from "./providers";
import "./globals.css";

export const metadata = { title: "Twicewrit · Service desk", description: "Every action, verified." };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body><Providers>{children}</Providers></body></html>;
}
