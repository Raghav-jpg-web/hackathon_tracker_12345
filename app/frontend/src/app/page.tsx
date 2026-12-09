'use client';

import React, { useEffect, useState, useCallback } from 'react';
import { 
  Search, 
  Filter, 
  RotateCcw, 
  ArrowUpDown, 
  Loader2, 
  Sparkles,
  AlertCircle 
} from 'lucide-react';
import HackathonCard from '@/components/HackathonCard';
import { 
  HackathonSummary, 
  FilterOptions, 
  getHackathons, 
  getFilterOptions,
  getFollowedHackathons 
} from '@/lib/api';

export default function DiscoveryPage() {
  const [hackathons, setHackathons] = useState<HackathonSummary[]>([]);
  const [filterOptions, setFilterOptions] = useState<FilterOptions | null>(null);
  const [followedIds, setFollowedIds] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Search & Filter State
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedCountry, setSelectedCountry] = useState('');
  const [selectedMode, setSelectedMode] = useState('');
  const [selectedRegStatus, setSelectedRegStatus] = useState('');
  const [selectedSort, setSelectedSort] = useState('deadline_asc');
  const [currentPage, setCurrentPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [totalCount, setTotalCount] = useState(0);

  // Fetch filter options once
  useEffect(() => {
    getFilterOptions()
      .then(setFilterOptions)
      .catch((err) => console.warn('Failed to load filter options:', err));

    // Fetch followed IDs for bookmark state
    getFollowedHackathons(1)
      .then((res) => {
        const ids = new Set(res.items.map((item) => item.hackathon_id));
        setFollowedIds(ids);
      })
      .catch(() => {});
  }, []);

  // Fetch hackathons on filter or page change
  const loadHackathons = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getHackathons({
        q: searchQuery || undefined,
        country: selectedCountry || undefined,
        participation_mode: selectedMode || undefined,
        registration_status: selectedRegStatus || undefined,
        sort_by: selectedSort,
        page: currentPage,
        page_size: 12,
      });
      setHackathons(data.items);
      setTotalPages(data.total_pages || 1);
      setTotalCount(data.total || 0);
    } catch (err: any) {
      setError(err.message || 'Failed to load hackathons.');
    } finally {
      setLoading(false);
    }
  }, [searchQuery, selectedCountry, selectedMode, selectedRegStatus, selectedSort, currentPage]);

  useEffect(() => {
    loadHackathons();
  }, [loadHackathons]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setCurrentPage(1);
    loadHackathons();
  };

  const resetFilters = () => {
    setSearchQuery('');
    setSelectedCountry('');
    setSelectedMode('');
    setSelectedRegStatus('');
    setSelectedSort('deadline_asc');
    setCurrentPage(1);
  };

  const handleFollowToggle = (id: string, isFollowing: boolean) => {
    setFollowedIds((prev) => {
      const next = new Set(prev);
      if (isFollowing) next.add(id);
      else next.delete(id);
      return next;
    });
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      {/* Hero Header */}
      <div className="text-center max-w-3xl mx-auto mb-10">
        <div className="inline-flex items-center space-x-2 px-3 py-1 rounded-full text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200 mb-4">
          <Sparkles className="w-3.5 h-3.5 text-indigo-600" />
          <span>Real-time Multi-Platform Hackathon Ingestion</span>
        </div>
        <h1 className="text-4xl sm:text-5xl font-black text-slate-900 tracking-tight mb-3">
          Discover & Track Top <span className="text-indigo-600">Hackathons</span>
        </h1>
        <p className="text-base sm:text-lg text-slate-600">
          Aggregated across Devpost, MLH, HackerEarth, DoraHacks and more. Filter by format, track deadlines in verified UTC, and receive timely alerts.
        </p>
      </div>

      {/* Search Bar & Primary Filters */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4 sm:p-5 mb-8">
        <form onSubmit={handleSearchSubmit} className="flex flex-col md:flex-row gap-3">
          <div className="relative flex-1">
            <Search className="w-5 h-5 absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search by title, organizer, tech stack (Python, React) or theme (AI, Web3)..."
              className="w-full pl-11 pr-4 py-2.5 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500 text-sm placeholder:text-slate-400"
            />
          </div>
          <button
            type="submit"
            className="px-6 py-2.5 bg-indigo-600 text-white rounded-xl font-semibold text-sm hover:bg-indigo-700 transition-colors shadow-sm flex items-center justify-center gap-1.5"
          >
            <Search className="w-4 h-4" />
            <span>Search</span>
          </button>
        </form>

        {/* Filter Toolbar */}
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-5 gap-3 mt-4 pt-4 border-t border-slate-100">
          {/* Format / Mode */}
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 uppercase tracking-wider mb-1">
              Format
            </label>
            <select
              value={selectedMode}
              onChange={(e) => {
                setSelectedMode(e.target.value);
                setCurrentPage(1);
              }}
              className="w-full text-xs py-2 px-2.5 bg-slate-50 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              <option value="">All Formats</option>
              <option value="online">Online / Remote</option>
              <option value="offline">In-Person</option>
              <option value="hybrid">Hybrid</option>
            </select>
          </div>

          {/* Registration Status */}
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 uppercase tracking-wider mb-1">
              Registration
            </label>
            <select
              value={selectedRegStatus}
              onChange={(e) => {
                setSelectedRegStatus(e.target.value);
                setCurrentPage(1);
              }}
              className="w-full text-xs py-2 px-2.5 bg-slate-50 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              <option value="">All Statuses</option>
              <option value="open">Open for Registration</option>
              <option value="upcoming">Upcoming</option>
              <option value="closed">Closed</option>
            </select>
          </div>

          {/* Country */}
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 uppercase tracking-wider mb-1">
              Country
            </label>
            <select
              value={selectedCountry}
              onChange={(e) => {
                setSelectedCountry(e.target.value);
                setCurrentPage(1);
              }}
              className="w-full text-xs py-2 px-2.5 bg-slate-50 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              <option value="">All Countries</option>
              {filterOptions?.countries.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>

          {/* Sort By */}
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 uppercase tracking-wider mb-1">
              Sort By
            </label>
            <select
              value={selectedSort}
              onChange={(e) => {
                setSelectedSort(e.target.value);
                setCurrentPage(1);
              }}
              className="w-full text-xs py-2 px-2.5 bg-slate-50 rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              <option value="deadline_asc">Nearest Deadline</option>
              <option value="deadline_desc">Furthest Deadline</option>
              <option value="starts_at_asc">Earliest Event Date</option>
              <option value="created_at_desc">Recently Discovered</option>
            </select>
          </div>

          {/* Reset button */}
          <div className="flex items-end col-span-2 sm:col-span-1">
            <button
              onClick={resetFilters}
              className="w-full py-2 px-3 text-xs font-medium text-slate-600 hover:text-slate-900 bg-slate-100 hover:bg-slate-200 rounded-lg transition-colors flex items-center justify-center gap-1.5"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Reset Filters</span>
            </button>
          </div>
        </div>
      </div>

      {/* Results Header */}
      <div className="flex items-center justify-between mb-6">
        <div>
          <h2 className="text-xl font-bold text-slate-900">
            Hackathons <span className="text-sm font-normal text-slate-500">({totalCount} available)</span>
          </h2>
        </div>

        {totalPages > 1 && (
          <div className="text-xs text-slate-500">
            Page {currentPage} of {totalPages}
          </div>
        )}
      </div>

      {/* Error state */}
      {error && (
        <div className="rounded-xl bg-red-50 border border-red-200 p-5 mb-8 flex items-start space-x-3">
          <AlertCircle className="w-5 h-5 text-red-600 shrink-0 mt-0.5" />
          <div>
            <h4 className="text-sm font-semibold text-red-900">Unable to load hackathons</h4>
            <p className="text-xs text-red-700 mt-1">{error}</p>
            <button
              onClick={loadHackathons}
              className="mt-3 px-3 py-1 bg-red-600 text-white text-xs font-semibold rounded-md hover:bg-red-700"
            >
              Retry
            </button>
          </div>
        </div>
      )}

      {/* Loading Skeleton */}
      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {Array.from({ length: 6 }).map((_, idx) => (
            <div
              key={idx}
              className="h-72 rounded-xl bg-white border border-slate-200 animate-pulse p-5 flex flex-col justify-between"
            >
              <div className="space-y-3">
                <div className="h-5 bg-slate-200 rounded w-1/3" />
                <div className="h-6 bg-slate-200 rounded w-3/4" />
                <div className="h-12 bg-slate-100 rounded w-full" />
              </div>
              <div className="h-8 bg-slate-200 rounded w-full" />
            </div>
          ))}
        </div>
      ) : hackathons.length === 0 ? (
        <div className="text-center py-16 bg-white rounded-2xl border border-dashed border-slate-300">
          <div className="w-12 h-12 rounded-full bg-slate-100 text-slate-400 mx-auto flex items-center justify-center mb-3">
            <Search className="w-6 h-6" />
          </div>
          <h3 className="text-base font-bold text-slate-900 mb-1">No hackathons matched your filters</h3>
          <p className="text-sm text-slate-500 max-w-sm mx-auto mb-4">
            Try adjusting your search terms, removing country restrictions, or resetting your filter choices.
          </p>
          <button
            onClick={resetFilters}
            className="px-4 py-2 bg-indigo-600 text-white rounded-lg text-xs font-semibold hover:bg-indigo-700"
          >
            Clear All Filters
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {hackathons.map((h) => (
            <HackathonCard
              key={h.id}
              hackathon={h}
              initialFollowing={followedIds.has(h.id)}
              onFollowToggle={handleFollowToggle}
            />
          ))}
        </div>
      )}

      {/* Pagination Footer */}
      {totalPages > 1 && (
        <div className="flex items-center justify-center space-x-3 mt-10">
          <button
            disabled={currentPage <= 1 || loading}
            onClick={() => setCurrentPage((p) => Math.max(p - 1, 1))}
            className="px-4 py-2 border border-slate-200 rounded-lg text-xs font-semibold bg-white text-slate-700 hover:bg-slate-50 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            &larr; Previous
          </button>
          <span className="text-xs font-medium text-slate-600">
            Page {currentPage} of {totalPages}
          </span>
          <button
            disabled={currentPage >= totalPages || loading}
            onClick={() => setCurrentPage((p) => Math.min(p + 1, totalPages))}
            className="px-4 py-2 border border-slate-200 rounded-lg text-xs font-semibold bg-white text-slate-700 hover:bg-slate-50 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            Next &rarr;
          </button>
        </div>
      )}
    </div>
  );
}
