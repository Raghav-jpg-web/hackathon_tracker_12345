'use client';

import React, { useEffect, useState } from 'react';
import { 
  Settings, 
  Save, 
  CheckCircle2, 
  AlertCircle, 
  Loader2,
  Info 
} from 'lucide-react';
import { UserPreference, getOwnerPreferences, updateOwnerPreferences } from '@/lib/api';

export default function PreferencesPage() {
  const [pref, setPref] = useState<UserPreference | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Form states
  const [country, setCountry] = useState('');
  const [preferredLocation, setPreferredLocation] = useState('');
  const [onlineOffline, setOnlineOffline] = useState<'online' | 'offline' | 'hybrid' | 'any'>('any');
  const [educationLevel, setEducationLevel] = useState<'high_school' | 'undergraduate' | 'graduate' | 'postgraduate' | 'other' | 'any'>('any');
  const [degreeField, setDegreeField] = useState('');
  const [skillsStr, setSkillsStr] = useState('');
  const [themesStr, setThemesStr] = useState('');
  const [teamSizeMin, setTeamSizeMin] = useState(1);
  const [teamSizeMax, setTeamSizeMax] = useState(4);
  const [experienceLevel, setExperienceLevel] = useState<'beginner' | 'intermediate' | 'advanced' | 'any'>('any');

  useEffect(() => {
    async function load() {
      setLoading(true);
      try {
        const data = await getOwnerPreferences();
        setPref(data);
        setCountry(data.country || '');
        setPreferredLocation(data.preferred_location || '');
        setOnlineOffline(data.online_offline_preference || 'any');
        setEducationLevel(data.education_level || 'any');
        setDegreeField(data.degree_field || '');
        setSkillsStr((data.skills || data.technologies || []).join(', '));
        setThemesStr((data.themes || data.preferred_themes || []).join(', '));
        setTeamSizeMin(data.team_size_min || 1);
        setTeamSizeMax(data.team_size_max || 4);
        setExperienceLevel(data.experience_level || 'any');
      } catch (err: any) {
        setErrorMsg(err.message || 'Failed to load preferences.');
      } finally {
        setLoading(false);
      }
    }
    load();
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSuccessMsg(null);
    setErrorMsg(null);

    const skills = skillsStr.split(',').map((s) => s.trim()).filter(Boolean);
    const themes = themesStr.split(',').map((t) => t.trim()).filter(Boolean);

    try {
      const updated = await updateOwnerPreferences({
        country,
        preferred_location: preferredLocation,
        online_offline_preference: onlineOffline,
        education_level: educationLevel,
        degree_field: degreeField,
        skills,
        technologies: skills,
        themes,
        preferred_themes: themes,
        team_size_min: Number(teamSizeMin),
        team_size_max: Number(teamSizeMax),
        experience_level: experienceLevel,
      });
      setPref(updated);
      setSuccessMsg('Matching preferences successfully saved!');
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to save preferences.');
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="max-w-3xl mx-auto px-4 py-16 text-center">
        <Loader2 className="w-8 h-8 text-indigo-600 animate-spin mx-auto mb-3" />
        <p className="text-sm text-slate-500 font-medium">Loading owner preferences...</p>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      {/* Header */}
      <div className="mb-8 pb-6 border-b border-slate-200">
        <div className="inline-flex items-center space-x-2 px-3 py-1 rounded-full text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200 mb-2">
          <Settings className="w-3.5 h-3.5 text-indigo-600" />
          <span>Owner Personal Profile</span>
        </div>
        <h1 className="text-3xl font-black text-slate-900 tracking-tight">
          Matching & Eligibility Preferences
        </h1>
        <p className="text-sm text-slate-600 mt-1">
          Customize your location, skills, education, and preferred team sizes to guide the deterministic recommendation engine.
        </p>
      </div>

      {successMsg && (
        <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 rounded-xl p-4 mb-6 flex items-center space-x-3 text-xs">
          <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
          <span className="font-semibold">{successMsg}</span>
        </div>
      )}

      {errorMsg && (
        <div className="bg-red-50 border border-red-200 text-red-800 rounded-xl p-4 mb-6 flex items-center space-x-3 text-xs">
          <AlertCircle className="w-4 h-4 text-red-600 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-6">
        {/* Card 1: Skills & Technologies */}
        <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm">
          <h2 className="text-base font-bold text-slate-900 mb-1">Skills & Technical Stack</h2>
          <p className="text-xs text-slate-500 mb-4">
            Comma-separated programming languages, frameworks, or developer tools you want to use.
          </p>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              Technologies / Skills
            </label>
            <input
              type="text"
              value={skillsStr}
              onChange={(e) => setSkillsStr(e.target.value)}
              placeholder="Python, FastAPI, TypeScript, React, PyTorch, Docker"
              className="w-full text-sm py-2 px-3 bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
        </div>

        {/* Card 2: Preferred Themes */}
        <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm">
          <h2 className="text-base font-bold text-slate-900 mb-1">Hackathon Themes & Domains</h2>
          <p className="text-xs text-slate-500 mb-4">
            Topics and domains you are interested in building solutions for.
          </p>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              Themes
            </label>
            <input
              type="text"
              value={themesStr}
              onChange={(e) => setThemesStr(e.target.value)}
              placeholder="AI, Machine Learning, Web3, Climate, Healthcare, Developer Tools"
              className="w-full text-sm py-2 px-3 bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
        </div>

        {/* Card 3: Location & Format */}
        <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm">
          <h2 className="text-base font-bold text-slate-900 mb-4">Format & Location Settings</h2>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Format Preference
              </label>
              <select
                value={onlineOffline}
                onChange={(e: any) => setOnlineOffline(e.target.value)}
                className="w-full text-xs py-2 px-2.5 bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
              >
                <option value="any">Any (Online or In-Person)</option>
                <option value="online">Online / Remote Only</option>
                <option value="offline">In-Person Only</option>
                <option value="hybrid">Hybrid</option>
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Home Country
              </label>
              <input
                type="text"
                value={country}
                onChange={(e) => setCountry(e.target.value)}
                placeholder="India, United States, Germany..."
                className="w-full text-xs py-2 px-3 bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Preferred City/Region
              </label>
              <input
                type="text"
                value={preferredLocation}
                onChange={(e) => setPreferredLocation(e.target.value)}
                placeholder="Bangalore, Berlin, SF..."
                className="w-full text-xs py-2 px-3 bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>
          </div>
        </div>

        {/* Card 4: Education & Team Size */}
        <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm">
          <h2 className="text-base font-bold text-slate-900 mb-4">Education & Team Criteria</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Education Level
              </label>
              <select
                value={educationLevel}
                onChange={(e: any) => setEducationLevel(e.target.value)}
                className="w-full text-xs py-2 px-2.5 bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
              >
                <option value="any">Any / Unspecified</option>
                <option value="undergraduate">Undergraduate Student</option>
                <option value="graduate">Graduate Student</option>
                <option value="postgraduate">Postgraduate / PhD</option>
                <option value="high_school">High School Student</option>
                <option value="other">Working Professional / Other</option>
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Degree / Specialization
              </label>
              <input
                type="text"
                value={degreeField}
                onChange={(e) => setDegreeField(e.target.value)}
                placeholder="Computer Science, AI, Engineering..."
                className="w-full text-xs py-2 px-3 bg-slate-50 border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 pt-4 border-t border-slate-100">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Minimum Team Size
              </label>
              <input
                type="number"
                min={1}
                max={10}
                value={teamSizeMin}
                onChange={(e) => setTeamSizeMin(parseInt(e.target.value) || 1)}
                className="w-full text-xs py-2 px-3 bg-slate-50 border border-slate-200 rounded-lg"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Maximum Team Size
              </label>
              <input
                type="number"
                min={1}
                max={20}
                value={teamSizeMax}
                onChange={(e) => setTeamSizeMax(parseInt(e.target.value) || 4)}
                className="w-full text-xs py-2 px-3 bg-slate-50 border border-slate-200 rounded-lg"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Self Experience Level
              </label>
              <select
                value={experienceLevel}
                onChange={(e: any) => setExperienceLevel(e.target.value)}
                className="w-full text-xs py-2 px-2.5 bg-slate-50 border border-slate-200 rounded-lg"
              >
                <option value="any">Any Experience</option>
                <option value="beginner">Beginner</option>
                <option value="intermediate">Intermediate</option>
                <option value="advanced">Advanced</option>
              </select>
            </div>
          </div>
        </div>

        {/* Save Button */}
        <div className="flex justify-end">
          <button
            type="submit"
            disabled={saving}
            className="px-6 py-2.5 bg-indigo-600 text-white rounded-xl text-sm font-semibold hover:bg-indigo-700 transition-colors shadow-sm flex items-center gap-2 disabled:opacity-50"
          >
            {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
            <span>Save Preferences</span>
          </button>
        </div>
      </form>
    </div>
  );
}
