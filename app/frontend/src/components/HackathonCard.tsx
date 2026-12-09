'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { 
  Calendar, 
  MapPin, 
  Globe, 
  Users, 
  Trophy, 
  Bookmark, 
  BookmarkCheck, 
  ExternalLink,
  Clock,
  ShieldAlert,
  ShieldCheck
} from 'lucide-react';
import { HackathonSummary, followHackathon, unfollowHackathon } from '@/lib/api';

interface HackathonCardProps {
  hackathon: HackathonSummary;
  initialFollowing?: boolean;
  onFollowToggle?: (id: string, isFollowing: boolean) => void;
}

export default function HackathonCard({
  hackathon,
  initialFollowing = false,
  onFollowToggle,
}: HackathonCardProps) {
  const [isFollowing, setIsFollowing] = useState(initialFollowing);
  const [loadingFollow, setLoadingFollow] = useState(false);

  const handleFollowClick = async (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setLoadingFollow(true);
    try {
      if (isFollowing) {
        await unfollowHackathon(hackathon.id);
        setIsFollowing(false);
        onFollowToggle?.(hackathon.id, false);
      } else {
        await followHackathon(hackathon.id);
        setIsFollowing(true);
        onFollowToggle?.(hackathon.id, true);
      }
    } catch (err: any) {
      console.error('Follow toggle error:', err);
      if (err.message?.includes('401') || err.message?.includes('authentication') || err.message?.includes('Unauthorized')) {
        alert('Owner sign-in required: Please sign in to the Owner Portal to bookmark hackathons and receive deadline alerts.');
        window.location.href = '/owner/login';
      }
    } finally {
      setLoadingFollow(false);
    }
  };

  // Format dates
  const deadlineStr = hackathon.registration_deadline
    ? new Date(hackathon.registration_deadline).toLocaleDateString(undefined, {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
      })
    : null;

  const modeBadge = {
    online: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    offline: 'bg-purple-50 text-purple-700 border-purple-200',
    hybrid: 'bg-blue-50 text-blue-700 border-blue-200',
    unknown: 'bg-slate-100 text-slate-700 border-slate-200',
  }[hackathon.participation_mode || 'unknown'];

  return (
    <div className="bg-white rounded-xl border border-slate-200 shadow-sm hover:shadow-md transition-all duration-200 flex flex-col justify-between overflow-hidden group">
      <div className="p-5">
        {/* Top Badges & Follow Button */}
        <div className="flex items-start justify-between gap-3 mb-3">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className={`px-2.5 py-0.5 rounded-full text-xs font-semibold border ${modeBadge}`}>
              {hackathon.participation_mode.toUpperCase()}
            </span>

            {hackathon.registration_status === 'open' && (
              <span className="px-2.5 py-0.5 rounded-full text-xs font-medium bg-emerald-100 text-emerald-800">
                Open
              </span>
            )}
            {hackathon.registration_status === 'closed' && (
              <span className="px-2.5 py-0.5 rounded-full text-xs font-medium bg-slate-100 text-slate-600">
                Closed
              </span>
            )}

            {hackathon.is_timezone_known ? (
              <span className="inline-flex items-center text-[11px] text-slate-500 font-medium" title="Authoritative UTC deadline">
                <ShieldCheck className="w-3 h-3 text-emerald-600 mr-0.5" /> UTC
              </span>
            ) : (
              <span className="inline-flex items-center text-[11px] text-amber-600 font-medium" title="Timezone is approximate/unverified">
                <ShieldAlert className="w-3 h-3 text-amber-500 mr-0.5" /> Unverified TZ
              </span>
            )}
          </div>

          <button
            onClick={handleFollowClick}
            disabled={loadingFollow}
            className={`p-1.5 rounded-lg border transition-colors ${
              isFollowing
                ? 'bg-indigo-50 border-indigo-200 text-indigo-600'
                : 'bg-white border-slate-200 text-slate-400 hover:text-slate-700 hover:bg-slate-50'
            }`}
            title={isFollowing ? 'Unfollow hackathon' : 'Follow hackathon'}
          >
            {isFollowing ? (
              <BookmarkCheck className="w-5 h-5 fill-indigo-600 text-indigo-600" />
            ) : (
              <Bookmark className="w-5 h-5" />
            )}
          </button>
        </div>

        {/* Title & Organizer */}
        <Link href={`/hackathons/${hackathon.id}`}>
          <h3 className="font-bold text-lg text-slate-900 group-hover:text-indigo-600 transition-colors line-clamp-1 mb-1">
            {hackathon.title}
          </h3>
        </Link>
        {hackathon.organizer && (
          <p className="text-xs font-medium text-slate-500 mb-3 line-clamp-1">
            By {hackathon.organizer}
          </p>
        )}

        {/* Description snippet */}
        {hackathon.description && (
          <p className="text-sm text-slate-600 line-clamp-2 mb-4">
            {hackathon.description}
          </p>
        )}

        {/* Metadata Details */}
        <div className="space-y-1.5 text-xs text-slate-600 mb-4">
          {deadlineStr && (
            <div className="flex items-center text-slate-700 font-medium">
              <Clock className="w-3.5 h-3.5 text-indigo-500 mr-1.5 shrink-0" />
              <span>Deadline: {deadlineStr}</span>
            </div>
          )}

          {hackathon.country && (
            <div className="flex items-center">
              <MapPin className="w-3.5 h-3.5 text-slate-400 mr-1.5 shrink-0" />
              <span>{hackathon.location ? `${hackathon.location}, ` : ''}{hackathon.country}</span>
            </div>
          )}

          {(hackathon.min_team_size || hackathon.max_team_size) && (
            <div className="flex items-center">
              <Users className="w-3.5 h-3.5 text-slate-400 mr-1.5 shrink-0" />
              <span>Team: {hackathon.min_team_size || 1} - {hackathon.max_team_size || 'Unlimited'} members</span>
            </div>
          )}

          {hackathon.prize_value_usd && hackathon.prize_value_usd > 0 && (
            <div className="flex items-center text-amber-700 font-semibold">
              <Trophy className="w-3.5 h-3.5 text-amber-500 mr-1.5 shrink-0" />
              <span>${hackathon.prize_value_usd.toLocaleString()} Prize Pool</span>
            </div>
          )}
        </div>

        {/* Tags */}
        <div className="flex flex-wrap gap-1">
          {hackathon.themes?.slice(0, 3).map((theme) => (
            <span
              key={theme}
              className="inline-block px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 text-slate-700"
            >
              #{theme}
            </span>
          ))}
          {hackathon.technologies?.slice(0, 3).map((tech) => (
            <span
              key={tech}
              className="inline-block px-2 py-0.5 rounded text-[11px] font-medium bg-indigo-50 text-indigo-700"
            >
              {tech}
            </span>
          ))}
        </div>
      </div>

      {/* Card Footer */}
      <div className="px-5 py-3 bg-slate-50 border-t border-slate-100 flex items-center justify-between">
        <Link
          href={`/hackathons/${hackathon.id}`}
          className="text-xs font-semibold text-indigo-600 hover:text-indigo-800 transition-colors"
        >
          View Details &rarr;
        </Link>
        {hackathon.event_url && (
          <a
            href={hackathon.event_url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-xs text-slate-500 hover:text-slate-800 flex items-center gap-1 transition-colors"
          >
            <span>Original Site</span>
            <ExternalLink className="w-3 h-3" />
          </a>
        )}
      </div>
    </div>
  );
}
