'use client';

import React, { useEffect, useState, useCallback } from 'react';
import Link from 'next/link';
import { 
  Sparkles, 
  RotateCcw, 
  CheckCircle2, 
  XCircle, 
  HelpCircle, 
  ExternalLink, 
  Bookmark, 
  BookmarkCheck,
  Loader2,
  AlertCircle,
  SlidersHorizontal 
} from 'lucide-react';
import { 
  RecommendationItem, 
  getRecommendations, 
  refreshRecommendations,
  followHackathon, 
  unfollowHackathon, 
  getFollowedHackathons 
} from '@/lib/api';

export default function RecommendationsPage() {
  const [recommendations, setRecommendations] = useState<RecommendationItem[]>([]);
  const [followedIds, setFollowedIds] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Filters
  const [eligibilityFilter, setEligibilityFilter] = useState('');
  const [minScore, setMinScore] = useState(0.0);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getRecommendations({
        eligibility_status: eligibilityFilter || undefined,
        min_score: minScore > 0 ? minScore : undefined,
        sort_by: 'score_desc',
        page,
      });
      setRecommendations(data.items);
      setTotalPages(data.total_pages || 1);

      const follows = await getFollowedHackathons(1);
      setFollowedIds(new Set(follows.items.map((f) => f.hackathon_id)));
    } catch (err: any) {
      setError(err.message || 'Failed to load recommendations.');
    } finally {
      setLoading(false);
    }
  }, [eligibilityFilter, minScore, page]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleRefresh = async () => {
    setRefreshing(true);
    try {
      await refreshRecommendations();
      await loadData();
    } catch (err: any) {
      alert(`Refresh error: ${err.message}`);
    } finally {
      setRefreshing(false);
    }
  };

  const handleFollowToggle = async (hackathonId: string) => {
    const isCurrentlyFollowing = followedIds.has(hackathonId);
    try {
      if (isCurrentlyFollowing) {
        await unfollowHackathon(hackathonId);
        setFollowedIds((prev) => {
          const n = new Set(prev);
          n.delete(hackathonId);
          return n;
        });
      } else {
        await followHackathon(hackathonId);
        setFollowedIds((prev) => {
          const n = new Set(prev);
          n.add(hackathonId);
          return n;
        });
      }
    } catch (err) {
      console.error(err);
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      {/* Top Banner */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-8 pb-6 border-b border-slate-200">
        <div>
          <div className="inline-flex items-center space-x-2 px-3 py-1 rounded-full text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200 mb-2">
            <Sparkles className="w-3.5 h-3.5 text-indigo-600" />
            <span>AI-Assisted Personalization Engine</span>
          </div>
          <h1 className="text-3xl font-black text-slate-900 tracking-tight">
            Personalized Hackathon Matches
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Deterministic eligibility evaluation combined with transparent relevance scoring and AI explanations.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <Link
            href="/owner/preferences"
            className="px-4 py-2 border border-slate-300 rounded-xl text-xs font-semibold text-slate-700 hover:bg-slate-50 transition-colors shadow-sm"
          >
            Edit Matching Preferences
          </Link>
          <button
            onClick={handleRefresh}
            disabled={refreshing}
            className="px-4 py-2 bg-indigo-600 text-white rounded-xl text-xs font-semibold hover:bg-indigo-700 transition-colors shadow-sm flex items-center gap-1.5 disabled:opacity-50"
          >
            {refreshing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RotateCcw className="w-3.5 h-3.5" />}
            <span>Refresh Recommendations</span>
          </button>
        </div>
      </div>

      {/* Filter toolbar */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 mb-6 flex flex-wrap items-center justify-between gap-4 text-xs">
        <div className="flex items-center gap-4">
          <span className="font-semibold text-slate-700 flex items-center gap-1.5">
            <SlidersHorizontal className="w-4 h-4 text-slate-400" />
            <span>Filter Matches:</span>
          </span>

          <select
            value={eligibilityFilter}
            onChange={(e) => {
              setEligibilityFilter(e.target.value);
              setPage(1);
            }}
            className="py-1.5 px-3 bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500 font-medium"
          >
            <option value="">All Eligibility States</option>
            <option value="eligible">Eligible Only</option>
            <option value="unknown">Unknown Eligibility</option>
            <option value="ineligible">Ineligible</option>
          </select>

          <select
            value={minScore}
            onChange={(e) => {
              setMinScore(parseFloat(e.target.value));
              setPage(1);
            }}
            className="py-1.5 px-3 bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500 font-medium"
          >
            <option value="0">Any Match Score</option>
            <option value="0.5">50%+ Match</option>
            <option value="0.7">70%+ Match</option>
            <option value="0.85">85%+ Match (Strong)</option>
          </select>
        </div>

        <div className="text-slate-500">
          Showing <strong>{recommendations.length}</strong> recommendations
        </div>
      </div>

      {/* Error State */}
      {error && (
        <div className="bg-red-50 border border-red-200 rounded-xl p-4 mb-6 flex items-center space-x-3 text-xs text-red-700">
          <AlertCircle className="w-4 h-4 text-red-600 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Results */}
      {loading ? (
        <div className="space-y-4">
          {Array.from({ length: 4 }).map((_, idx) => (
            <div key={idx} className="h-44 bg-white border border-slate-200 rounded-2xl animate-pulse p-6" />
          ))}
        </div>
      ) : recommendations.length === 0 ? (
        <div className="bg-white border border-dashed border-slate-300 rounded-2xl p-12 text-center">
          <Sparkles className="w-8 h-8 text-indigo-400 mx-auto mb-2" />
          <h3 className="font-bold text-slate-800 text-sm mb-1">No recommendations match your criteria</h3>
          <p className="text-xs text-slate-500 mb-4">
            Try adjusting your score filter or click &quot;Refresh Recommendations&quot; to re-evaluate active events.
          </p>
          <button
            onClick={handleRefresh}
            className="px-4 py-2 bg-indigo-600 text-white text-xs font-semibold rounded-lg hover:bg-indigo-700"
          >
            Run Refresh Calculation
          </button>
        </div>
      ) : (
        <div className="space-y-5">
          {recommendations.map((rec) => {
            const h = rec.hackathon;
            const scorePct = Math.round(rec.relevance_score * 100);
            const isFollowing = followedIds.has(rec.hackathon_id);

            const eligBadge = {
              eligible: {
                bg: 'bg-emerald-50 text-emerald-800 border-emerald-200',
                icon: CheckCircle2,
                label: 'ELIGIBLE',
              },
              ineligible: {
                bg: 'bg-red-50 text-red-800 border-red-200',
                icon: XCircle,
                label: 'INELIGIBLE',
              },
              unknown: {
                bg: 'bg-amber-50 text-amber-800 border-amber-200',
                icon: HelpCircle,
                label: 'UNKNOWN',
              },
            }[rec.eligibility_status];

            const StatusIcon = eligBadge.icon;

            return (
              <div
                key={rec.id}
                className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 hover:shadow-md transition-shadow"
              >
                <div className="flex flex-col lg:flex-row lg:items-start justify-between gap-6">
                  {/* Left: Event Details & Explanation */}
                  <div className="flex-1">
                    <div className="flex flex-wrap items-center gap-2 mb-2">
                      <span className={`px-2.5 py-0.5 rounded-full text-xs font-bold border flex items-center gap-1 ${eligBadge.bg}`}>
                        <StatusIcon className="w-3.5 h-3.5" />
                        <span>{eligBadge.label}</span>
                      </span>

                      {h?.participation_mode && (
                        <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-slate-100 text-slate-700">
                          {h.participation_mode.toUpperCase()}
                        </span>
                      )}

                      {h?.registration_deadline && (
                        <span className="text-xs text-slate-500 font-medium">
                          Deadline: {new Date(h.registration_deadline).toLocaleDateString()}
                        </span>
                      )}
                    </div>

                    <Link href={`/hackathons/${rec.hackathon_id}`}>
                      <h2 className="text-xl font-bold text-slate-900 hover:text-indigo-600 transition-colors mb-1">
                        {h?.title || 'Unknown Hackathon'}
                      </h2>
                    </Link>

                    {h?.organizer && (
                      <p className="text-xs text-slate-500 font-medium mb-3">
                        Organized by {h.organizer}
                      </p>
                    )}

                    {/* AI Explanation Callout */}
                    {rec.ai_explanation && (
                      <div className="bg-indigo-50/70 border border-indigo-100 rounded-xl p-3.5 text-xs text-indigo-900 leading-relaxed mb-4">
                        <strong className="font-semibold block text-indigo-950 mb-0.5">
                          💡 Match Explanation:
                        </strong>
                        {rec.ai_explanation}
                      </div>
                    )}

                    {/* Score Breakdown Bars */}
                    {rec.score_breakdown && (
                      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-2 border-t border-slate-100 text-[11px] text-slate-600">
                        <div>
                          <span className="text-slate-400 block">Themes:</span>
                          <span className="font-semibold">
                            {Math.round((rec.score_breakdown.theme_similarity || 0) * 100)}%
                          </span>
                        </div>
                        <div>
                          <span className="text-slate-400 block">Tech Stack:</span>
                          <span className="font-semibold">
                            {Math.round((rec.score_breakdown.tech_similarity || 0) * 100)}%
                          </span>
                        </div>
                        <div>
                          <span className="text-slate-400 block">Mode/Format:</span>
                          <span className="font-semibold">
                            {Math.round((rec.score_breakdown.mode_compatibility || 0) * 100)}%
                          </span>
                        </div>
                        <div>
                          <span className="text-slate-400 block">Team/Edu:</span>
                          <span className="font-semibold">
                            {Math.round((rec.score_breakdown.education_team_compatibility || 0) * 100)}%
                          </span>
                        </div>
                      </div>
                    )}
                  </div>

                  {/* Right: Relevance Score Dial & Actions */}
                  <div className="flex flex-row lg:flex-col items-center lg:items-end justify-between gap-4 lg:w-48 shrink-0 border-t lg:border-t-0 pt-4 lg:pt-0 border-slate-100">
                    <div className="text-right">
                      <div className="text-3xl font-black text-indigo-600">
                        {scorePct}%
                      </div>
                      <div className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
                        Relevance Score
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => handleFollowToggle(rec.hackathon_id)}
                        className={`p-2 rounded-xl border text-xs font-semibold flex items-center gap-1.5 transition-colors ${
                          isFollowing
                            ? 'bg-indigo-50 border-indigo-200 text-indigo-700'
                            : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'
                        }`}
                        title={isFollowing ? 'Unfollow' : 'Follow & Alert'}
                      >
                        {isFollowing ? (
                          <BookmarkCheck className="w-4 h-4 text-indigo-600" />
                        ) : (
                          <Bookmark className="w-4 h-4" />
                        )}
                        <span>{isFollowing ? 'Following' : 'Follow'}</span>
                      </button>

                      <Link
                        href={`/hackathons/${rec.hackathon_id}`}
                        className="p-2 bg-slate-100 hover:bg-slate-200 rounded-xl text-slate-700 transition-colors"
                        title="View details"
                      >
                        <ExternalLink className="w-4 h-4" />
                      </Link>
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
