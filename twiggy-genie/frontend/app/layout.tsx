import './style.css';
import type { ReactNode } from 'react';
export const metadata={title:'Twiggy Genie | Food, thoughtfully ordered',description:'Order food through a safe AI-powered assistant.'};
export default function RootLayout({children}:{children:ReactNode}){return <html lang="en"><body>{children}</body></html>}
