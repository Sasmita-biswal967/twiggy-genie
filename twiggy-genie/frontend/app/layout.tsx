import './style.css';
import type { ReactNode } from 'react';

export const metadata = {
  title: 'Twiggy Genie | Good food. Good mood.',
  description: 'Discover thoughtful food picks, chat with your AI food companion and order with dietary preferences in control.',
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return <html lang="en"><body>{children}</body></html>;
}
