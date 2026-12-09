'use client';

import React, { useEffect, useState } from 'react';
import { 
  Bell, 
  Mail, 
  Send, 
  CheckCircle2, 
  AlertCircle, 
  Loader2, 
  Clock, 
  XCircle,
  RefreshCw 
} from 'lucide-react';
import { 
  NotificationPreference, 
  NotificationRecord, 
  getNotificationPreferences, 
  updateNotificationPreferences, 
  getNotificationHistory,
  triggerNotificationDispatch 
} from '@/lib/api';

export default function NotificationsPage() {
  const [pref, setPref] = useState<NotificationPreference | null>(null);
  const [history, setHistory] = useState<NotificationRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [dispatching, setDispatching] = useState(false);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Form states
  const [emailEnabled, setEmailEnabled] = useState(true);
  const [reminder7d, setReminder7d] = useState(true);
  const [reminder3d, setReminder3d] = useState(true);
  const [reminder1d, setReminder1d] = useState(true);

  const loadData = async () => {
    setLoading(true);
    try {
      const p = await getNotificationPreferences();
      setPref(p);
      setEmailEnabled(p.email_enabled);
      setReminder7d(p.reminder_7_days);
      setReminder3d(p.reminder_3_days);
      setReminder1d(p.reminder_1_day);

      const h = await getNotificationHistory(1);
      setHistory(h.items);
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to load notifications.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const handleSavePreferences = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSuccessMsg(null);
    setErrorMsg(null);
    try {
      const updated = await updateNotificationPreferences({
        email_enabled: emailEnabled,
        reminder_7_days: reminder7d,
        reminder_3_days: reminder3d,
        reminder_1_day: reminder1d,
      });
      setPref(updated);
      setSuccessMsg('Notification settings successfully updated!');
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to update preferences.');
    } finally {
      setSaving(false);
    }
  };

  const handleTestDispatch = async () => {
    setDispatching(true);
    setSuccessMsg(null);
    setErrorMsg(null);
    try {
      const res = await triggerNotificationDispatch();
      setSuccessMsg(`Dispatched ${res.dispatched_count} pending notifications.`);
      const h = await getNotificationHistory(1);
      setHistory(h.items);
    } catch (err: any) {
      setErrorMsg(err.message || 'Dispatch failed.');
    } finally {
      setDispatching(false);
    }
  };

  if (loading) {
    return (
      <div className="max-w-4xl mx-auto px-4 py-16 text-center">
        <Loader2 className="w-8 h-8 text-indigo-600 animate-spin mx-auto mb-3" />
        <p className="text-sm text-slate-500 font-medium">Loading notification settings & logs...</p>
      </div>
    );
  }

  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      {/* Header */}
      <div className="mb-8 pb-6 border-b border-slate-200">
        <div className="inline-flex items-center space-x-2 px-3 py-1 rounded-full text-xs font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200 mb-2">
          <Bell className="w-3.5 h-3.5 text-indigo-600" />
          <span>Email Alert Engine</span>
        </div>
        <h1 className="text-3xl font-black text-slate-900 tracking-tight">
          Notification Settings & Delivery History
        </h1>
        <p className="text-sm text-slate-600 mt-1">
          Configure automated registration deadline alerts (via Resend) and monitor dispatch attempts.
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

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-8 mb-10">
        {/* Left: Preferences Form */}
        <div className="lg:col-span-1 bg-white rounded-2xl border border-slate-200 p-6 shadow-sm">
          <h2 className="text-base font-bold text-slate-900 mb-4 flex items-center gap-2">
            <Mail className="w-4 h-4 text-indigo-600" />
            <span>Reminder Preferences</span>
          </h2>

          <form onSubmit={handleSavePreferences} className="space-y-4">
            <div className="flex items-center justify-between p-3 bg-slate-50 rounded-xl border border-slate-200">
              <div>
                <span className="text-xs font-bold text-slate-800 block">Master Email Toggle</span>
                <span className="text-[11px] text-slate-500">Enable automated reminders</span>
              </div>
              <input
                type="checkbox"
                checked={emailEnabled}
                onChange={(e) => setEmailEnabled(e.target.checked)}
                className="w-4 h-4 text-indigo-600 rounded border-slate-300 focus:ring-indigo-500"
              />
            </div>

            <div className="space-y-2 pt-2 border-t border-slate-100">
              <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider block">
                Scheduled Intervals:
              </span>

              <label className="flex items-center space-x-2 text-xs text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={reminder7d}
                  onChange={(e) => setReminder7d(e.target.checked)}
                  disabled={!emailEnabled}
                  className="w-4 h-4 text-indigo-600 rounded border-slate-300 disabled:opacity-50"
                />
                <span>7 Days Before Deadline</span>
              </label>

              <label className="flex items-center space-x-2 text-xs text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={reminder3d}
                  onChange={(e) => setReminder3d(e.target.checked)}
                  disabled={!emailEnabled}
                  className="w-4 h-4 text-indigo-600 rounded border-slate-300 disabled:opacity-50"
                />
                <span>3 Days Before Deadline</span>
              </label>

              <label className="flex items-center space-x-2 text-xs text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={reminder1d}
                  onChange={(e) => setReminder1d(e.target.checked)}
                  disabled={!emailEnabled}
                  className="w-4 h-4 text-indigo-600 rounded border-slate-300 disabled:opacity-50"
                />
                <span>1 Day Before Deadline (Final Alert)</span>
              </label>
            </div>

            <button
              type="submit"
              disabled={saving}
              className="w-full mt-4 px-4 py-2 bg-indigo-600 text-white rounded-xl text-xs font-semibold hover:bg-indigo-700 transition-colors shadow-sm disabled:opacity-50"
            >
              {saving ? 'Saving...' : 'Save Notification Settings'}
            </button>
          </form>

          {/* Manual Dispatch Trigger */}
          <div className="mt-6 pt-6 border-t border-slate-200">
            <h3 className="text-xs font-bold text-slate-900 mb-1">Manual Dispatch Trigger</h3>
            <p className="text-[11px] text-slate-500 mb-3">
              Trigger background sending of any currently due pending reminders.
            </p>
            <button
              onClick={handleTestDispatch}
              disabled={dispatching}
              className="w-full px-3 py-2 bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-xl text-xs font-semibold flex items-center justify-center gap-1.5 transition-colors"
            >
              {dispatching ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
              <span>Dispatch Due Notifications Now</span>
            </button>
          </div>
        </div>

        {/* Right: Notification History Table */}
        <div className="lg:col-span-2 bg-white rounded-2xl border border-slate-200 p-6 shadow-sm overflow-hidden">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-base font-bold text-slate-900">Delivery History & Status</h2>
            <button
              onClick={loadData}
              className="text-xs text-slate-500 hover:text-slate-800 flex items-center gap-1"
            >
              <RefreshCw className="w-3 h-3" />
              <span>Refresh</span>
            </button>
          </div>

          {history.length === 0 ? (
            <div className="text-center py-12 border border-dashed border-slate-200 rounded-xl">
              <Clock className="w-6 h-6 text-slate-300 mx-auto mb-2" />
              <p className="text-xs text-slate-500">No notifications scheduled or dispatched yet.</p>
              <p className="text-[11px] text-slate-400 mt-1">
                Follow an active hackathon with a verified UTC deadline to automatically generate reminder jobs.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs text-slate-600">
                <thead className="bg-slate-50 border-b border-slate-200 text-[11px] font-semibold text-slate-500 uppercase">
                  <tr>
                    <th className="py-2.5 px-3">Type</th>
                    <th className="py-2.5 px-3">Status</th>
                    <th className="py-2.5 px-3">Scheduled For</th>
                    <th className="py-2.5 px-3">Sent At</th>
                    <th className="py-2.5 px-3">Attempts</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {history.map((record) => {
                    const statusPill = {
                      sent: 'bg-emerald-50 text-emerald-700 border-emerald-200',
                      pending: 'bg-blue-50 text-blue-700 border-blue-200',
                      failed: 'bg-red-50 text-red-700 border-red-200',
                      cancelled: 'bg-slate-100 text-slate-500 border-slate-200',
                    }[record.status];

                    return (
                      <tr key={record.id} className="hover:bg-slate-50/50">
                        <td className="py-3 px-3 font-semibold text-slate-800">
                          {record.notification_type}
                        </td>
                        <td className="py-3 px-3">
                          <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${statusPill}`}>
                            {record.status.toUpperCase()}
                          </span>
                        </td>
                        <td className="py-3 px-3">
                          {new Date(record.scheduled_at).toLocaleString()}
                        </td>
                        <td className="py-3 px-3">
                          {record.sent_at ? new Date(record.sent_at).toLocaleString() : '—'}
                        </td>
                        <td className="py-3 px-3">
                          {record.attempt_count}
                          {record.last_error && (
                            <span className="block text-[10px] text-red-500 truncate max-w-xs" title={record.last_error}>
                              Error: {record.last_error}
                            </span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
