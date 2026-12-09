'use client';

import React, { useEffect, useState, use } from 'react';
import Link from 'next/link';
import { 
  ArrowLeft, 
  Calendar, 
  MapPin, 
  Clock, 
  Users, 
  Trophy, 
  Bookmark, 
  BookmarkCheck, 
  ExternalLink,
  ShieldCheck,
  ShieldAlert,
  Loader2,
  AlertCircle
} from 'lucide-react';
import { HackathonDetail, getHackathonDetail, followHackathon, unfollowHackathon, getFollowedHackathons } from '@/lib/api';

export default function HackathonDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const resolvedParams = use(params);
  const hackathonId = resolvedParams.id;

  const [hackathon, setHackathon] = useState<HackathonDetail | null>(null);
  const [isFollowing, setIsFollowing] = useState(false);
  const [loading, setLoading] = useState(true);
  const [followLoading, setFollowLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const detail = await getHackathonDetail(hackathonId);
        setHackathon(detail);

        // Check if followed
        const follows = await getFollowedHackathons(1);
        const followed = follows.items.some((f) => f.hackathon_id === hackathonId && f.is_following);
        setIsFollowing(followed);
      } catch (err: any) {
        setError(err.message || 'Hackathon could not be found.');
      } finally {
        setLoading(false);
      }
    }
    load();
  }, [hackathonId]);

  const handleFollowToggle = async () => {
    if (!hackathon) return;
    setFollowLoading(true);
    try {
      if (isFollowing) {
        await unfollowHackathon(hackathon.id);
        setIsFollowing(false);
      } else {
        await followHackathon(hackathon.id);
        setIsFollowing(true);
      }
    } catch (err: any) {
      alert(`Follow error: ${err.message}`);
    } finally {
      setFollowLoading(false);
    }
  };

  if (loading) {
    return (
      <div className="max-w-4xl mx-auto px-4 py-16 text-center">
        <Loader2 className="w-8 h-8 text-indigo-600 animate-spin mx-auto mb-3" />
        <p className="text-sm text-slate-500 font-medium">Loading hackathon details...</p>
      </div>
    );
  }

  if (error || !hackathon) {
    return (
      <div className="max-w-3xl mx-auto px-4 py-16">
        <div className="bg-red-50 border border-red-200 rounded-2xl p-6 text-center">
          <AlertCircle className="w-8 h-8 text-red-600 mx-auto mb-2" />
          <h2 className="text-lg font-bold text-red-900 mb-1">Event Not Found</h2>
          <p className="text-sm text-red-700 mb-4">{error || 'This hackathon does not exist or was removed.'}</p>
          <Link
            href="/"
            className="inline-flex items-center space-x-1.5 px-4 py-2 bg-red-600 text-white rounded-lg text-xs font-semibold hover:bg-red-700"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>Return to Discovery</span>
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      {/* Back link */}
      <Link
        href="/"
        className="inline-flex items-center space-x-1.5 text-xs font-semibold text-slate-500 hover:text-slate-900 mb-6 transition-colors"
      >
        <ArrowLeft className="w-4 h-4" />
        <span>Back to all hackathons</span>
      </Link>

      {/* Main Header Card */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 sm:p-8 mb-8">
        <div className="flex flex-col md:flex-row md:items-start justify-between gap-6">
          <div className="flex-1">
            <div className="flex flex-wrap items-center gap-2 mb-3">
              <span className="px-3 py-1 rounded-full text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200 uppercase tracking-wide">
                {hackathon.participation_mode}
              </span>
              <span className="px-3 py-1 rounded-full text-xs font-medium bg-slate-100 text-slate-700">
                Status: {hackathon.event_status}
              </span>
              {hackathon.registration_status && (
                <span className="px-3 py-1 rounded-full text-xs font-medium bg-emerald-100 text-emerald-800">
                  Reg: {hackathon.registration_status}
                </span>
              )}
            </div>

            <h1 className="text-2xl sm:text-3xl font-black text-slate-900 mb-2">
              {hackathon.title}
            </h1>
            {hackathon.organizer && (
              <p className="text-sm font-medium text-slate-600 mb-4">
                Organized by <strong className="text-slate-800">{hackathon.organizer}</strong>
              </p>
            )}

            {/* Quick Badges */}
            <div className="flex flex-wrap items-center gap-4 text-xs text-slate-600">
              {hackathon.country && (
                <div className="flex items-center">
                  <MapPin className="w-4 h-4 text-slate-400 mr-1" />
                  <span>{hackathon.location ? `${hackathon.location}, ` : ''}{hackathon.country}</span>
                </div>
              )}
              {(hackathon.min_team_size || hackathon.max_team_size) && (
                <div className="flex items-center">
                  <Users className="w-4 h-4 text-slate-400 mr-1" />
                  <span>Team: {hackathon.min_team_size || 1} to {hackathon.max_team_size || 'Unlimited'} members</span>
                </div>
              )}
              {hackathon.prize_value_usd && hackathon.prize_value_usd > 0 && (
                <div className="flex items-center text-amber-700 font-semibold">
                  <Trophy className="w-4 h-4 text-amber-500 mr-1" />
                  <span>${hackathon.prize_value_usd.toLocaleString()} Prize Pool</span>
                </div>
              )}
            </div>
          </div>

          {/* Action Buttons */}
          <div className="flex flex-row md:flex-col items-center gap-3 shrink-0">
            <button
              onClick={handleFollowToggle}
              disabled={followLoading}
              className={`w-full px-5 py-2.5 rounded-xl font-semibold text-xs transition-colors flex items-center justify-center gap-2 border shadow-sm ${
                isFollowing
                  ? 'bg-indigo-50 border-indigo-200 text-indigo-700 hover:bg-indigo-100'
                  : 'bg-white border-slate-300 text-slate-700 hover:bg-slate-50'
              }`}
            >
              {isFollowing ? (
                <>
                  <BookmarkCheck className="w-4 h-4 text-indigo-600" />
                  <span>Following Event</span>
                </>
              ) : (
                <>
                  <Bookmark className="w-4 h-4" />
                  <span>Follow & Get Alerts</span>
                </>
              )}
            </button>

            {(hackathon.registration_url || hackathon.event_url) && (
              <a
                href={hackathon.registration_url || hackathon.event_url || '#'}
                target="_blank"
                rel="noopener noreferrer"
                className="w-full px-5 py-2.5 bg-indigo-600 text-white rounded-xl font-semibold text-xs hover:bg-indigo-700 transition-colors shadow-sm flex items-center justify-center gap-1.5"
              >
                <span>Register on Site</span>
                <ExternalLink className="w-3.5 h-3.5" />
              </a>
            )}
          </div>
        </div>
      </div>

      {/* Grid: Details & Timezone Safety */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
        {/* Important Dates */}
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-3">
          <h3 className="font-bold text-sm text-slate-900 border-b border-slate-100 pb-2 flex items-center gap-2">
            <Calendar className="w-4 h-4 text-indigo-600" />
            <span>Key Event Dates</span>
          </h3>

          <div className="text-xs space-y-2">
            <div>
              <span className="text-slate-500 block">Registration Deadline:</span>
              <span className="font-semibold text-slate-800">
                {hackathon.registration_deadline
                  ? new Date(hackathon.registration_deadline).toLocaleString()
                  : 'Not specified'}
              </span>
            </div>
            <div>
              <span className="text-slate-500 block">Event Starts:</span>
              <span className="font-medium text-slate-700">
                {hackathon.event_starts_at
                  ? new Date(hackathon.event_starts_at).toLocaleString()
                  : 'Not specified'}
              </span>
            </div>
            <div>
              <span className="text-slate-500 block">Event Ends:</span>
              <span className="font-medium text-slate-700">
                {hackathon.event_ends_at
                  ? new Date(hackathon.event_ends_at).toLocaleString()
                  : 'Not specified'}
              </span>
            </div>
          </div>
        </div>

        {/* Timezone Provenance Safety Card */}
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-3">
          <h3 className="font-bold text-sm text-slate-900 border-b border-slate-100 pb-2 flex items-center gap-2">
            {hackathon.is_timezone_known ? (
              <ShieldCheck className="w-4 h-4 text-emerald-600" />
            ) : (
              <ShieldAlert className="w-4 h-4 text-amber-500" />
            )}
            <span>Timezone Provenance</span>
          </h3>

          <div className="text-xs space-y-2">
            {hackathon.is_timezone_known ? (
              <div className="bg-emerald-50 text-emerald-800 p-3 rounded-lg border border-emerald-200">
                <p className="font-semibold mb-0.5">Verified UTC Instant</p>
                <p className="text-[11px] text-emerald-700">
                  This deadline has verified timezone metadata. Automatic reminders can be scheduled safely.
                </p>
              </div>
            ) : (
              <div className="bg-amber-50 text-amber-800 p-3 rounded-lg border border-amber-200">
                <p className="font-semibold mb-0.5">Unverified Timezone</p>
                <p className="text-[11px] text-amber-700">
                  Original source did not declare an unambiguous timezone. Automated email reminders are disabled for safety.
                </p>
              </div>
            )}
            {hackathon.timezone && (
              <p className="text-[11px] text-slate-500">
                Source Timezone: <code>{hackathon.timezone}</code>
              </p>
            )}
          </div>
        </div>

        {/* Prizes & Summary */}
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-3">
          <h3 className="font-bold text-sm text-slate-900 border-b border-slate-100 pb-2 flex items-center gap-2">
            <Trophy className="w-4 h-4 text-amber-500" />
            <span>Prizes & Awards</span>
          </h3>

          <div className="text-xs space-y-2">
            {hackathon.prize_value_usd && hackathon.prize_value_usd > 0 ? (
              <div>
                <span className="text-slate-500 block">Total Pool:</span>
                <span className="text-base font-bold text-amber-700">
                  ${hackathon.prize_value_usd.toLocaleString()} USD
                </span>
              </div>
            ) : (
              <p className="text-slate-500">Prizes not disclosed or non-monetary awards.</p>
            )}
            {hackathon.prize_description && (
              <p className="text-slate-600 text-[11px] line-clamp-3">
                {hackathon.prize_description}
              </p>
            )}
          </div>
        </div>
      </div>

      {/* Description & Eligibility Rules */}
      <div className="space-y-6">
        {/* About / Description */}
        {hackathon.description && (
          <div className="bg-white rounded-2xl border border-slate-200 p-6 sm:p-8 shadow-sm">
            <h2 className="text-lg font-bold text-slate-900 mb-3">About the Hackathon</h2>
            <p className="text-sm text-slate-700 leading-relaxed whitespace-pre-line">
              {hackathon.description}
            </p>
          </div>
        )}

        {/* Eligibility Text */}
        {hackathon.eligibility_text && (
          <div className="bg-white rounded-2xl border border-slate-200 p-6 sm:p-8 shadow-sm">
            <h2 className="text-lg font-bold text-slate-900 mb-2">Eligibility Rules & Requirements</h2>
            <div className="bg-slate-50 p-4 rounded-xl border border-slate-200 text-xs text-slate-700 leading-relaxed whitespace-pre-line font-mono">
              {hackathon.eligibility_text}
            </div>
          </div>
        )}

        {/* Tags */}
        <div className="bg-white rounded-2xl border border-slate-200 p-6 sm:p-8 shadow-sm">
          <h3 className="text-sm font-bold text-slate-900 mb-3">Themes & Technologies</h3>
          <div className="flex flex-wrap gap-2">
            {hackathon.themes?.map((t) => (
              <span key={t} className="px-3 py-1 bg-slate-100 text-slate-800 rounded-lg text-xs font-semibold">
                #{t}
              </span>
            ))}
            {hackathon.technologies?.map((tech) => (
              <span key={tech} className="px-3 py-1 bg-indigo-50 text-indigo-700 rounded-lg text-xs font-semibold border border-indigo-100">
                {tech}
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
