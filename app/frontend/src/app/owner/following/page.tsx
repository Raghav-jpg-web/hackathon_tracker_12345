'use client';

import React, { useEffect, useState } from 'react';
import Link from 'next/link';
import { 
  BookmarkCheck, 
  Trash2, 
  Calendar, 
  ExternalLink, 
  Loader2, 
  AlertCircle,
  Clock 
} from 'lucide-react';
import { FollowItem, getFollowedHackathons, unfollowHackathon } from '@/lib/api';

export default function FollowingPage() {
  const [follows, setFollows] = useState<FollowItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getFollowedHackathons(page);
      setFollows(data.items);
      setTotalPages(data.total_pages || 1);
    } catch (err: any) {
      setError(err.message || 'Failed to load followed hackathons.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [page]);

  const handleUnfollow = async (hackathonId: string) => {
    try {
      await unfollowHackathon(hackathonId);
      setFollows((prev) => prev.filter((item) => item.hackathon_id !== hackathonId));
    } catch (err: any) {
      alert(`Failed to unfollow: ${err.message}`);
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      {/* Header */}
      <div className="mb-8 pb-6 border-b border-slate-200">
        <div className="inline-flex items-center space-x-2 px-3 py-1 rounded-full text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200 mb-2">
          <BookmarkCheck className="w-3.5 h-3.5 text-indigo-600" />
          <span>Bookmarked Hackathons</span>
        </div>
        <h1 className="text-3xl font-black text-slate-900 tracking-tight">
          Followed Hackathons
        </h1>
        <p className="text-sm text-slate-600 mt-1">
          Events you have saved. Email reminders (7d, 3d, 1d) are automatically scheduled for verified deadlines.
        </p>
      </div>

      {error && (
        <div className="bg-red-50 border border-red-200 text-red-800 rounded-xl p-4 mb-6 flex items-center space-x-3 text-xs">
          <AlertCircle className="w-4 h-4 text-red-600 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {loading ? (
        <div className="space-y-4">
          {Array.from({ length: 3 }).map((_, idx) => (
            <div key={idx} className="h-28 bg-white border border-slate-200 rounded-xl animate-pulse" />
          ))}
        </div>
      ) : follows.length === 0 ? (
        <div className="bg-white border border-dashed border-slate-300 rounded-2xl p-12 text-center">
          <BookmarkCheck className="w-8 h-8 text-slate-400 mx-auto mb-2" />
          <h3 className="font-bold text-slate-800 text-sm mb-1">No followed hackathons yet</h3>
          <p className="text-xs text-slate-500 mb-4">
            Browse active events in the Discovery feed and click the bookmark button to track deadlines.
          </p>
          <Link
            href="/"
            className="px-4 py-2 bg-indigo-600 text-white text-xs font-semibold rounded-lg hover:bg-indigo-700 transition-colors"
          >
            Explore Hackathons
          </Link>
        </div>
      ) : (
        <div className="space-y-4">
          {follows.map((item) => {
            const h = item.hackathon;
            return (
              <div
                key={item.id}
                className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm hover:shadow-md transition-shadow flex flex-col sm:flex-row sm:items-center justify-between gap-4"
              >
                <div className="flex-1">
                  <div className="flex items-center gap-2 mb-1">
                    <span className="px-2 py-0.5 rounded text-[11px] font-semibold bg-indigo-50 text-indigo-700 uppercase">
                      {h?.participation_mode || 'Format'}
                    </span>
                    {h?.registration_status && (
                      <span className="px-2 py-0.5 rounded text-[11px] font-medium bg-emerald-100 text-emerald-800">
                        {h.registration_status}
                      </span>
                    )}
                  </div>

                  <Link href={`/hackathons/${item.hackathon_id}`}>
                    <h2 className="text-base font-bold text-slate-900 hover:text-indigo-600 transition-colors">
                      {h?.title || 'Unknown Hackathon'}
                    </h2>
                  </Link>

                  <div className="flex flex-wrap items-center gap-4 text-xs text-slate-500 mt-2">
                    {h?.registration_deadline && (
                      <div className="flex items-center text-slate-700 font-medium">
                        <Clock className="w-3.5 h-3.5 text-indigo-500 mr-1" />
                        <span>Deadline: {new Date(h.registration_deadline).toLocaleDateString()}</span>
                      </div>
                    )}
                    <div>
                      <span>Followed on: {new Date(item.followed_at).toLocaleDateString()}</span>
                    </div>
                  </div>

                  {item.notes && (
                    <div className="mt-2 text-xs text-slate-600 bg-slate-50 p-2 rounded-lg border border-slate-100 italic">
                      Note: {item.notes}
                    </div>
                  )}
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  <Link
                    href={`/hackathons/${item.hackathon_id}`}
                    className="p-2 bg-slate-100 hover:bg-slate-200 rounded-lg text-slate-700 transition-colors text-xs font-semibold flex items-center gap-1"
                  >
                    <span>Details</span>
                    <ExternalLink className="w-3.5 h-3.5" />
                  </Link>

                  <button
                    onClick={() => handleUnfollow(item.hackathon_id)}
                    className="p-2 bg-red-50 hover:bg-red-100 text-red-600 rounded-lg transition-colors text-xs font-semibold flex items-center gap-1 border border-red-200"
                    title="Unfollow and cancel reminders"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    <span>Unfollow</span>
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
