import type { Metadata } from 'next';
import './globals.css';
import Navbar from '@/components/Navbar';

export const metadata: Metadata = {
  title: 'Hackathon Tracker — AI-Powered Discovery & Deadline Reminders',
  description: 'Search, filter, track and receive personalized recommendations and deadline reminders for developer hackathons worldwide.',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="flex flex-col min-h-screen bg-slate-50 text-slate-900 antialiased">
        <Navbar />
        <main className="flex-1">{children}</main>
        <footer className="border-t border-slate-200 bg-white py-8">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-4 text-xs text-slate-500">
            <div>
              <span className="font-semibold text-slate-700">Hackathon Tracker</span> &copy; {new Date().getFullYear()}. All rights reserved.
            </div>
            <div className="flex items-center space-x-6">
              <span>Public Read-Only Discovery</span>
              <span>&bull;</span>
              <span>Owner Personalization Portal</span>
              <span>&bull;</span>
              <span>Deterministic UTC Deadlines</span>
            </div>
          </div>
        </footer>
      </body>
    </html>
  );
}
