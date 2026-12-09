/**
 * TypeScript API definitions and client helpers.
 *
 * Enforces strict security:
 * - Public endpoints query the backend (or proxy) without secrets.
 * - Owner-only endpoints are routed through the secure server-side proxy
 *   at `/api/proxy/*`, which injects the OWNER_API_KEY server-side.
 * - Browser code NEVER contains or accesses OWNER_API_KEY.
 */

export interface HackathonSummary {
  id: string;
  title: string;
  slug: string;
  description?: string | null;
  organizer?: string | null;
  country?: string | null;
  location?: string | null;
  participation_mode: 'online' | 'offline' | 'hybrid' | 'unknown';
  event_status: 'upcoming' | 'ongoing' | 'completed' | 'cancelled' | 'unknown';
  registration_status: 'open' | 'closed' | 'upcoming' | 'unknown';
  verification_status: 'verified' | 'unverified' | 'conflicted' | 'stale';
  registration_deadline?: string | null;
  event_starts_at?: string | null;
  is_timezone_known: boolean;
  themes?: string[] | null;
  technologies?: string[] | null;
  min_team_size?: number | null;
  max_team_size?: number | null;
  has_prizes?: boolean | null;
  prize_value_usd?: number | null;
  event_url?: string | null;
  created_at: string;
}

export interface HackathonDetail extends HackathonSummary {
  registration_url?: string | null;
  registration_opens_at?: string | null;
  event_ends_at?: string | null;
  timezone?: string | null;
  eligibility_text?: string | null;
  prize_description?: string | null;
}

export interface PagedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface FilterOptions {
  countries: string[];
  participation_modes: string[];
  themes: string[];
  technologies: string[];
  event_statuses: string[];
  registration_statuses: string[];
  total_active_hackathons: number;
}

export interface UserPreference {
  id?: string;
  user_id?: string;
  country?: string | null;
  preferred_location?: string | null;
  online_offline_preference?: 'online' | 'offline' | 'hybrid' | 'any';
  education_level?: 'high_school' | 'undergraduate' | 'graduate' | 'postgraduate' | 'other' | 'any';
  degree_field?: string | null;
  skills?: string[] | null;
  technologies?: string[] | null;
  themes?: string[] | null;
  preferred_themes?: string[] | null;
  team_size_min?: number | null;
  team_size_max?: number | null;
  experience_level?: 'beginner' | 'intermediate' | 'advanced' | 'any';
}

export interface RecommendationItem {
  id: string;
  user_id: string;
  hackathon_id: string;
  eligibility_status: 'eligible' | 'ineligible' | 'unknown';
  eligibility_reasons?: {
    status?: string;
    summary?: string;
    passed_checks?: string[];
    failed_checks?: string[];
    unknown_checks?: string[];
  };
  relevance_score: number;
  score_breakdown?: {
    theme_similarity?: number;
    tech_similarity?: number;
    mode_compatibility?: number;
    education_team_compatibility?: number;
  };
  ai_explanation?: string | null;
  ai_themes?: {
    matched_themes?: string[];
    matched_tech?: string[];
  };
  scoring_version?: string;
  computed_at: string;
  hackathon?: HackathonSummary;
}

export interface FollowItem {
  id: string;
  user_id: string;
  hackathon_id: string;
  is_following: boolean;
  notes?: string | null;
  followed_at: string;
  created_at: string;
  hackathon?: HackathonSummary;
}

export interface NotificationPreference {
  id?: string;
  email_enabled: boolean;
  reminder_7_days: boolean;
  reminder_3_days: boolean;
  reminder_1_day: boolean;
  reminder_days_before?: number[];
}

export interface NotificationRecord {
  id: string;
  user_id: string;
  hackathon_id: string;
  notification_type: string;
  channel: string;
  scheduled_at: string;
  sent_at?: string | null;
  status: 'pending' | 'sent' | 'failed' | 'cancelled';
  attempt_count: number;
  last_error?: string | null;
  created_at: string;
}

// Client fetch wrapper for internal Next.js proxy
async function proxyFetch<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`/api/proxy${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...options?.headers,
    },
  });

  if (!res.ok) {
    let errorMsg = `Request failed (${res.status})`;
    try {
      const errJson = await res.json();
      errorMsg = errJson.error?.message || errJson.detail || errorMsg;
    } catch {
      // Ignore json parse error
    }
    throw new Error(errorMsg);
  }

  return res.json() as Promise<T>;
}

// Public API methods
export async function getHackathons(params: Record<string, string | number | boolean | undefined>): Promise<PagedResponse<HackathonSummary>> {
  const query = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== '' && v !== null) {
      query.set(k, String(v));
    }
  }
  return proxyFetch<PagedResponse<HackathonSummary>>(`/hackathons?${query.toString()}`);
}

export async function getHackathonDetail(id: string): Promise<HackathonDetail> {
  return proxyFetch<HackathonDetail>(`/hackathons/${id}`);
}

export async function getFilterOptions(): Promise<FilterOptions> {
  return proxyFetch<FilterOptions>(`/hackathons/filters`);
}

// Owner-only API methods (routed through authenticated server proxy)
export async function getOwnerPreferences(): Promise<UserPreference> {
  return proxyFetch<UserPreference>(`/preferences`);
}

export async function updateOwnerPreferences(data: Partial<UserPreference>): Promise<UserPreference> {
  return proxyFetch<UserPreference>(`/preferences`, {
    method: 'PUT',
    body: JSON.stringify(data),
  });
}

export async function getRecommendations(params?: { min_score?: number; eligibility_status?: string; sort_by?: string; page?: number }): Promise<PagedResponse<RecommendationItem>> {
  const query = new URLSearchParams();
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== '') query.set(k, String(v));
    }
  }
  return proxyFetch<PagedResponse<RecommendationItem>>(`/recommendations?${query.toString()}`);
}

export async function refreshRecommendations(): Promise<{ total_evaluated: number; matches_created_or_updated: number }> {
  return proxyFetch<{ total_evaluated: number; matches_created_or_updated: number }>(`/recommendations/refresh`, {
    method: 'POST',
  });
}

export async function getFollowedHackathons(page: number = 1): Promise<PagedResponse<FollowItem>> {
  return proxyFetch<PagedResponse<FollowItem>>(`/hackathons/following?page=${page}`);
}

export async function followHackathon(id: string, notes?: string): Promise<FollowItem> {
  return proxyFetch<FollowItem>(`/hackathons/${id}/follow`, {
    method: 'POST',
    body: JSON.stringify({ notes }),
  });
}

export async function unfollowHackathon(id: string): Promise<FollowItem> {
  return proxyFetch<FollowItem>(`/hackathons/${id}/unfollow`, {
    method: 'POST',
  });
}

export async function getNotificationPreferences(): Promise<NotificationPreference> {
  return proxyFetch<NotificationPreference>(`/notifications/preferences`);
}

export async function updateNotificationPreferences(data: Partial<NotificationPreference>): Promise<NotificationPreference> {
  return proxyFetch<NotificationPreference>(`/notifications/preferences`, {
    method: 'PUT',
    body: JSON.stringify(data),
  });
}

export async function getNotificationHistory(page: number = 1): Promise<PagedResponse<NotificationRecord>> {
  return proxyFetch<PagedResponse<NotificationRecord>>(`/notifications/history?page=${page}`);
}

export async function triggerNotificationDispatch(): Promise<{ dispatched_count: number }> {
  return proxyFetch<{ dispatched_count: number }>(`/notifications/dispatch`, {
    method: 'POST',
  });
}
