/**
 * AnimeReelBot — Dashboard JavaScript
 *
 * Handles API calls, live status polling, modals, drag-and-drop, scheduling, and toasts.
 */

// ═══════════════════════════════════════════════════════════════════
// API Client
// ═══════════════════════════════════════════════════════════════════

async function api(method, path, body = null) {
    const opts = {
        method,
        headers: { 'Content-Type': 'application/json' },
    };
    if (body) opts.body = JSON.stringify(body);

    const res = await fetch(path, opts);

    if (res.status === 401) {
        window.location.href = '/login';
        return null;
    }

    if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: 'Unknown error' }));
        throw new Error(err.detail || `Request failed: ${res.status}`);
    }

    return res.json();
}

// ═══════════════════════════════════════════════════════════════════
// Toast Notifications
// ═══════════════════════════════════════════════════════════════════

function showToast(message, type = 'info') {
    const container = document.getElementById('toastContainer');
    if (!container) return;

    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;
    toast.textContent = message;
    container.appendChild(toast);

    setTimeout(() => toast.remove(), 3500);
}

// ═══════════════════════════════════════════════════════════════════
// Modal helpers
// ═══════════════════════════════════════════════════════════════════

function showModal(id) {
    const modal = document.getElementById(id);
    if (modal) modal.style.display = 'flex';
}

function hideModal(id) {
    const modal = document.getElementById(id);
    if (modal) modal.style.display = 'none';
}

function showAddAccountModal() { showModal('addAccountModal'); }
function showAddEpisodeModal() { showModal('addEpisodeModal'); }
function showBulkAddModal() { showModal('bulkAddModal'); }

// Close modals on overlay click
document.addEventListener('click', (e) => {
    if (e.target.classList.contains('modal-overlay')) {
        e.target.style.display = 'none';
    }
});

// Close modals on Escape key
document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
        document.querySelectorAll('.modal-overlay').forEach(m => m.style.display = 'none');
    }
});

// ═══════════════════════════════════════════════════════════════════
// Account Actions
// ═══════════════════════════════════════════════════════════════════

async function handleAddAccount(e) {
    e.preventDefault();
    try {
        const hashtagsRaw = document.getElementById('acc-hashtags').value;
        const hashtags = hashtagsRaw
            .split(',')
            .map(h => h.trim())
            .filter(h => h)
            .map(h => h.startsWith('#') ? h : '#' + h);

        await api('POST', '/api/accounts', {
            id: document.getElementById('acc-id').value.trim(),
            username: document.getElementById('acc-username').value.trim(),
            password: document.getElementById('acc-password').value,
            anime_name: document.getElementById('acc-anime').value.trim(),
            hashtags,
        });

        showToast('Account created! Note: Instagram login is verified during posting.', 'success');
        hideModal('addAccountModal');
        setTimeout(() => location.reload(), 500);
    } catch (err) {
        showToast(err.message, 'error');
    }
    return false;
}

async function pauseAccount(id) {
    try {
        await api('POST', `/api/accounts/${id}/pause`);
        showToast('Account paused', 'info');
        setTimeout(() => location.reload(), 500);
    } catch (err) {
        showToast(err.message, 'error');
    }
}

async function resumeAccount(id) {
    try {
        await api('POST', `/api/accounts/${id}/resume`);
        showToast('Account resumed', 'success');
        setTimeout(() => location.reload(), 500);
    } catch (err) {
        showToast(err.message, 'error');
    }
}

async function deleteAccount(id) {
    if (!confirm(`Delete account "${id}" and all its data? This cannot be undone.`)) return;
    try {
        await api('DELETE', `/api/accounts/${id}`);
        showToast('Account deleted', 'info');
        setTimeout(() => window.location.href = '/dashboard', 500);
    } catch (err) {
        showToast(err.message, 'error');
    }
}

async function testLogin(id) {
    const btn = document.getElementById('btn-test-login');
    if (!btn) return;

    const originalText = btn.textContent;
    btn.disabled = true;
    btn.textContent = '⏳ Testing...';

    try {
        const res = await api('POST', `/api/accounts/${id}/test-login`);
        showToast(res.message || 'Instagram login successful!', 'success');
    } catch (err) {
        showToast(err.message || 'Instagram login failed.', 'error');
    } finally {
        btn.disabled = false;
        btn.textContent = originalText;
    }
}

// ═══════════════════════════════════════════════════════════════════
// Global Controls & Settings
// ═══════════════════════════════════════════════════════════════════

async function pauseAllAccounts() {
    try {
        const res = await api('POST', '/api/pause-all');
        showToast(res.detail || 'All accounts paused', 'info');
        setTimeout(() => location.reload(), 600);
    } catch (err) {
        showToast(err.message, 'error');
    }
}

async function resumeAllAccounts() {
    try {
        const res = await api('POST', '/api/resume-all');
        showToast(res.detail || 'All accounts resumed', 'success');
        setTimeout(() => location.reload(), 600);
    } catch (err) {
        showToast(err.message, 'error');
    }
}

// ── Drive + Telegram integrations ───────────────────────────────────
async function showIntegrations() {
    showModal('integrationsModal');
    try {
        const c = await api('GET', '/api/integrations');
        if (!c) return;
        document.getElementById('intg-enabled').checked = !!c.enabled;
        document.getElementById('intg-drive-remote').value = c.drive?.remote || '';
        document.getElementById('intg-drive-folder').value = c.drive?.folder || '';
        document.getElementById('intg-short-base').value = c.shortener?.api_base || '';
        document.getElementById('intg-short-token').value = c.shortener?.token || '';
        document.getElementById('intg-tg-token').value = c.telegram?.bot_token || '';
        document.getElementById('intg-tg-chat').value = c.telegram?.chat_id || '';
        document.getElementById('intg-tg-msg').value = c.telegram?.message_template || '';
        document.getElementById('intg-btn-watch').value = c.telegram?.button_watch || '';
        document.getElementById('intg-btn-download').value = c.telegram?.button_download || '';
        document.getElementById('intg-image-count').value = c.image_count || 8;
    } catch (err) {
        showToast(err.message, 'error');
    }
}

function _collectIntegrations() {
    return {
        enabled: document.getElementById('intg-enabled').checked,
        image_count: parseInt(document.getElementById('intg-image-count').value, 10) || 4,
        drive: {
            remote: document.getElementById('intg-drive-remote').value.trim(),
            folder: document.getElementById('intg-drive-folder').value.trim(),
        },
        shortener: {
            api_base: document.getElementById('intg-short-base').value.trim(),
            token: document.getElementById('intg-short-token').value.trim(),
        },
        telegram: {
            bot_token: document.getElementById('intg-tg-token').value.trim(),
            chat_id: document.getElementById('intg-tg-chat').value.trim(),
            message_template: document.getElementById('intg-tg-msg').value,
            button_watch: document.getElementById('intg-btn-watch').value.trim(),
            button_download: document.getElementById('intg-btn-download').value.trim(),
        },
    };
}

async function saveIntegrations() {
    try {
        const res = await api('POST', '/api/integrations', _collectIntegrations());
        showToast(res.detail || 'Saved', 'success');
    } catch (err) {
        showToast(err.message, 'error');
    }
}

async function testIntegration(service) {
    const el = document.getElementById(`intg-test-${service}`);
    if (el) { el.textContent = '⏳ saving & testing…'; el.className = 'intg-test'; }
    try {
        // Save current form values first so the test uses what's on screen.
        await api('POST', '/api/integrations', _collectIntegrations());
        const res = await api('POST', `/api/integrations/test/${service}`);
        if (el) {
            el.textContent = (res.ok ? '✅ ' : '❌ ') + res.message;
            el.className = 'intg-test ' + (res.ok ? 'intg-ok' : 'intg-fail');
        }
    } catch (err) {
        if (el) { el.textContent = '❌ ' + err.message; el.className = 'intg-test intg-fail'; }
    }
}

// ── Live system log viewer ──────────────────────────────────────────
let _systemLogTimer = null;

async function showSystemLogs() {
    showModal('systemLogsModal');
    await fetchSystemLogs(true);
    if (_systemLogTimer) clearInterval(_systemLogTimer);
    _systemLogTimer = setInterval(fetchSystemLogs, 2000);
}

function closeSystemLogs() {
    if (_systemLogTimer) { clearInterval(_systemLogTimer); _systemLogTimer = null; }
    hideModal('systemLogsModal');
}

async function fetchSystemLogs(forceScroll = false) {
    const modal = document.getElementById('systemLogsModal');
    const pre = document.getElementById('systemLogsContent');
    if (!modal || !pre) return;
    // Stop polling if the modal was closed via Escape / overlay click.
    if (modal.style.display === 'none') {
        if (_systemLogTimer) { clearInterval(_systemLogTimer); _systemLogTimer = null; }
        return;
    }
    try {
        const data = await api('GET', '/api/logs/system?lines=400');
        if (!data) return;
        // Keep position if the user scrolled up to read; else stick to bottom.
        const atBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 40;
        pre.textContent = (data.lines || []).join('\n');
        if (forceScroll || atBottom) pre.scrollTop = pre.scrollHeight;
    } catch (err) {
        // silent — don't spam toasts while polling
    }
}

async function showSettingsModal() {
    showModal('settingsModal');
    const checkbox = document.getElementById('setting-autostart');
    const help = document.getElementById('setting-autostart-help');
    if (!checkbox) return;

    checkbox.disabled = true;
    try {
        const s = await api('GET', '/api/settings');
        checkbox.checked = !!s.autostart_enabled;
        if (!s.autostart_supported) {
            checkbox.disabled = true;
            if (help) help.textContent = 'Auto-start is not supported on this platform.';
        } else {
            checkbox.disabled = false;
        }
    } catch (err) {
        showToast(err.message, 'error');
    }
}

async function toggleAutostart(enabled) {
    const checkbox = document.getElementById('setting-autostart');
    if (checkbox) checkbox.disabled = true;
    try {
        await api('POST', '/api/settings/autostart', { enabled });
        showToast(enabled ? 'Auto-start enabled' : 'Auto-start disabled', 'success');
    } catch (err) {
        showToast(err.message, 'error');
        if (checkbox) checkbox.checked = !enabled; // revert on failure
    } finally {
        if (checkbox) checkbox.disabled = false;
    }
}

// ═══════════════════════════════════════════════════════════════════
// Episode Actions
// ═══════════════════════════════════════════════════════════════════

async function handleAddEpisode(e, accountId) {
    e.preventDefault();
    try {
        const source = document.getElementById('ep-source').value.trim();
        const scheduleInput = document.getElementById('ep-schedule');

        // Auto-detect source type
        const isLocal = /^[a-zA-Z]:\\/.test(source) || source.startsWith('/') || source.startsWith('~');
        const sourceType = isLocal ? 'local' : 'url';

        const body = {
            source,
            source_type: sourceType,
            title: document.getElementById('ep-title').value.trim(),
        };

        // Include schedule if set
        if (scheduleInput && scheduleInput.value) {
            // Treat the input datetime-local string as IST
            const dateStr = scheduleInput.value + "+05:30";
            const localDate = new Date(dateStr);
            body.scheduled_start_at = localDate.toISOString();
        }

        await api('POST', `/api/accounts/${accountId}/episodes`, body);

        showToast('Episode added to queue! Clipping will start immediately.', 'success');
        hideModal('addEpisodeModal');
        setTimeout(() => location.reload(), 500);
    } catch (err) {
        showToast(err.message, 'error');
    }
    return false;
}

async function handleBulkAdd(e, accountId) {
    e.preventDefault();
    try {
        const entries = document.getElementById('bulk-entries').value;
        const result = await api('POST', `/api/accounts/${accountId}/episodes/bulk`, { entries });
        showToast(result.detail, 'success');
        hideModal('bulkAddModal');
        setTimeout(() => location.reload(), 500);
    } catch (err) {
        showToast(err.message, 'error');
    }
    return false;
}

async function deleteEpisode(accountId, episodeId) {
    if (!confirm('Delete this episode from the queue?')) return;
    try {
        await api('DELETE', `/api/accounts/${accountId}/episodes/${episodeId}`);
        showToast('Episode removed', 'info');
        // Remove the element from DOM
        const el = document.querySelector(`.episode-item[data-id="${episodeId}"]`);
        if (el) el.remove();
    } catch (err) {
        showToast(err.message, 'error');
    }
}

async function retryEpisode(accountId, episodeId) {
    try {
        await api('POST', `/api/accounts/${accountId}/episodes/${episodeId}/retry`);
        showToast('Episode queued for retry', 'success');
        setTimeout(() => location.reload(), 500);
    } catch (err) {
        showToast(err.message, 'error');
    }
}

async function skipEpisode(accountId, episodeId) {
    if (!confirm('Skip this episode?')) return;
    try {
        await api('POST', `/api/accounts/${accountId}/episodes/${episodeId}/skip`);
        showToast('Episode skipped', 'info');
        setTimeout(() => location.reload(), 500);
    } catch (err) {
        showToast(err.message, 'error');
    }
}

// ═══════════════════════════════════════════════════════════════════
// Episode Scheduling
// ═══════════════════════════════════════════════════════════════════

let _scheduleAccountId = null;
let _scheduleEpisodeId = null;

function showScheduleModal(accountId, episodeId, episodeTitle, scheduledStart) {
    _scheduleAccountId = accountId;
    _scheduleEpisodeId = episodeId;

    const nameEl = document.getElementById('scheduleEpisodeName');
    if (nameEl) {
        let cleanTitle = episodeTitle || 'Untitled';
        cleanTitle = cleanTitle.split('\n')[0].trim().replace(/\s+/g, ' ');
        if (cleanTitle.length > 60) {
            cleanTitle = cleanTitle.substring(0, 57) + '...';
        }
        nameEl.textContent = cleanTitle;
    }

    let targetTime = null;
    if (scheduledStart) {
        let parsedStart = scheduledStart;
        if (!parsedStart.endsWith('Z') && !parsedStart.includes('+')) {
            parsedStart += 'Z';
        }
        targetTime = new Date(parsedStart);
    }

    if (!targetTime || isNaN(targetTime.getTime())) {
        targetTime = new Date();
        targetTime.setMinutes(targetTime.getMinutes() + 5);
        targetTime.setMinutes(Math.ceil(targetTime.getMinutes() / 5) * 5);
        targetTime.setSeconds(0);
    }

    const input = document.getElementById('schedule-start-time');
    if (input) {
        input.value = toDatetimeLocalString(targetTime);
    }

    // Hide previous state
    const warningEl = document.getElementById('scheduleOverlapWarning');
    if (warningEl) warningEl.style.display = 'none';
    const previewEl = document.getElementById('timelinePreview');
    if (previewEl) previewEl.style.display = 'none';

    showModal('scheduleModal');

    // Auto-preview
    previewTimeline();
}

async function previewTimeline() {
    const input = document.getElementById('schedule-start-time');
    if (!input || !input.value || !_scheduleAccountId || !_scheduleEpisodeId) return;

    const localDate = new Date(input.value + "+05:30");
    const isoTime = localDate.toISOString();

    try {
        const timeline = await api('GET',
            `/api/accounts/${_scheduleAccountId}/episodes/${_scheduleEpisodeId}/timeline?start_time=${encodeURIComponent(isoTime)}`
        );

        const previewEl = document.getElementById('timelinePreview');
        const containerEl = document.getElementById('timelineContainer');
        const summaryEl = document.getElementById('timelineSummary');

        if (!timeline || !timeline.clip_times || timeline.clip_times.length === 0) {
            if (previewEl) previewEl.style.display = 'block';
            if (containerEl) containerEl.innerHTML = '<p class="text-muted">Episode not clipped yet. Timeline will be available after clipping completes.</p>';
            if (summaryEl) summaryEl.innerHTML = '';
            return;
        }

        // Render timeline
        if (previewEl) previewEl.style.display = 'block';
        if (containerEl) {
            containerEl.innerHTML = timeline.clip_times.map((clip, i) => {
                const time = new Date(clip.scheduled_at + 'Z');
                const isLast = i === timeline.clip_times.length - 1;
                return `
                    <div class="timeline-item ${isLast ? 'timeline-item-last' : ''}">
                        <div class="timeline-dot ${clip.status === 'posted' ? 'dot-posted' : ''}"></div>
                        <div class="timeline-content">
                            <span class="timeline-clip-label">Part ${clip.sequence}</span>
                            <span class="timeline-clip-time">${formatLocalTime(time)}</span>
                        </div>
                    </div>
                `;
            }).join('');
        }

        if (summaryEl && timeline.estimated_end_at) {
            const startTime = new Date(timeline.clip_times[0].scheduled_at + 'Z');
            const endTime = new Date(timeline.estimated_end_at + 'Z');
            const durationMs = endTime - startTime;
            const durationH = Math.floor(durationMs / 3600000);
            const durationM = Math.floor((durationMs % 3600000) / 60000);

            let durationStr = '';
            if (durationH > 0) durationStr += `${durationH}h `;
            durationStr += `${durationM}m`;

            summaryEl.innerHTML = `
                <div class="timeline-summary-content">
                    <div class="summary-row">
                        <span class="summary-label">📤 Start</span>
                        <span class="summary-value">${formatLocalTime(startTime)}</span>
                    </div>
                    <div class="summary-row">
                        <span class="summary-label">✅ Finish</span>
                        <span class="summary-value">${formatLocalTime(endTime)}</span>
                    </div>
                    <div class="summary-row">
                        <span class="summary-label">⏱ Duration</span>
                        <span class="summary-value">${durationStr}</span>
                    </div>
                    <div class="summary-row">
                        <span class="summary-label">📊 Total Clips</span>
                        <span class="summary-value">${timeline.total_clips}</span>
                    </div>
                </div>
            `;
        }
    } catch (err) {
        console.error('Timeline preview error:', err);
    }
}

async function confirmSchedule() {
    const input = document.getElementById('schedule-start-time');
    if (!input || !input.value) {
        showToast('Please select a start time', 'error');
        return;
    }

    const localDate = new Date(input.value + "+05:30");
    const isoTime = localDate.toISOString();

    const btn = document.getElementById('scheduleConfirmBtn');
    if (btn) {
        btn.disabled = true;
        btn.textContent = '⏳ Setting...';
    }

    try {
        const result = await api('PUT',
            `/api/accounts/${_scheduleAccountId}/episodes/${_scheduleEpisodeId}/schedule`,
            { scheduled_start_at: isoTime }
        );

        if (result.warning) {
            showToast(`Schedule set with warning: ${result.warning}`, 'warning');
        } else {
            showToast('Schedule set successfully!', 'success');
        }

        hideModal('scheduleModal');
        setTimeout(() => location.reload(), 500);
    } catch (err) {
        showToast(err.message, 'error');
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = 'Set Schedule';
        }
    }
}

// ═══════════════════════════════════════════════════════════════════
// Status Polling
// ═══════════════════════════════════════════════════════════════════

async function pollStatus() {
    try {
        const data = await api('GET', '/api/status');
        if (!data) return;

        for (const s of data.accounts) {
            // Update dashboard overview cards
            const epEl = document.getElementById(`status-episode-${s.account_id}`);
            if (epEl) {
                epEl.querySelector('.value').textContent = s.current_episode_title || '—';
            }

            const progEl = document.getElementById(`status-progress-${s.account_id}`);
            if (progEl) {
                if (s.current_clip && s.total_clips) {
                    progEl.querySelector('.value').textContent = `${s.current_clip} / ${s.total_clips} clips`;
                } else {
                    progEl.querySelector('.value').textContent = '—';
                }
            }

            const nextEl = document.getElementById(`status-next-${s.account_id}`);
            if (nextEl) {
                const valEl = nextEl.querySelector('.value');
                if (valEl) {
                    valEl.setAttribute('data-target-time', s.next_post_at || '');
                    valEl.textContent = formatCountdown(s.next_post_at);
                }
            }
        }

        // Pulse the refresh indicator
        const indicator = document.getElementById('refreshIndicator');
        if (indicator) {
            indicator.style.color = 'var(--success)';
            setTimeout(() => indicator.style.color = '', 500);
        }
    } catch (err) {
        // Silent fail on polling errors
    }
}

async function pollAccountStatus(accountId) {
    try {
        const s = await api('GET', `/api/accounts/${accountId}/status`);
        if (!s) return;

        const setVal = (id, val) => {
            const el = document.getElementById(id);
            if (el) el.textContent = val;
        };

        // Determine Bot Status display
        let botStatus = s.scheduler_status;
        if (s.account_status === 'paused') {
            botStatus = 'paused';
        } else if (s.scheduler_status === 'posting' || s.scheduler_status === 'catching_up') {
            botStatus = 'active';
        }
        
        const botStatusEl = document.getElementById('live-status');
        if (botStatusEl) {
            botStatusEl.textContent = botStatus;
            botStatusEl.className = `value badge badge-${botStatus}`;
        }

        // Determine Episode Status display
        const epStatusEl = document.getElementById('live-episode-status');
        if (epStatusEl) {
            const epStatus = s.episode_status || '—';
            epStatusEl.textContent = epStatus;
            epStatusEl.className = `value badge badge-${epStatus}`;
        }

        setVal('live-episode', s.current_episode_title || '—');

        if (s.current_clip && s.total_clips) {
            setVal('live-progress', `${s.current_clip} / ${s.total_clips} clips`);
        } else {
            setVal('live-progress', '—');
        }

        const nextEl = document.getElementById('live-next-post');
        if (nextEl) {
            nextEl.setAttribute('data-target-time', s.next_post_at || '');
            nextEl.textContent = formatCountdown(s.next_post_at);
        }

    } catch (err) {
        // Silent fail
    }
}

async function loadAccountLogs(accountId) {
    try {
        const logs = await api('GET', `/api/accounts/${accountId}/logs`);
        if (!logs) return;

        const container = document.getElementById('logList');
        if (!container) return;

        if (logs.length === 0) {
            container.innerHTML = '<p class="text-muted" style="padding:1rem">No activity yet.</p>';
            return;
        }

        container.innerHTML = logs.map(log => `
            <div class="log-entry">
                <span class="log-type log-type-${log.event_type}">${log.event_type}</span>
                <span class="log-message" title="${escapeHtml(log.message)}">${escapeHtml(cleanLogMessage(log.message))}</span>
                <span class="log-time">${formatTime(log.created_at)}</span>
            </div>
        `).join('');
    } catch (err) {
        // Silent fail
    }
}

async function clearLogs(accountId) {
    if (!confirm('Clear all activity logs for this account?')) return;
    try {
        await api('DELETE', `/api/accounts/${accountId}/logs`);
        showToast('Logs cleared', 'info');
        loadAccountLogs(accountId);
    } catch (err) {
        showToast(err.message, 'error');
    }
}

// ═══════════════════════════════════════════════════════════════════
// Drag & Drop / Bulk Upload & Sort & Default Title
// ═══════════════════════════════════════════════════════════════════

async function saveAsDefaultTitle(textareaId) {
    const textarea = document.getElementById(textareaId);
    if (!textarea) return;
    const title = textarea.value.trim();
    try {
        await api('PUT', `/api/accounts/${CURRENT_ACCOUNT}/default-title`, { default_title: title });
        showToast('Default title saved successfully!', 'success');
        
        // Keep both textareas in sync
        const singleTitleInput = document.getElementById('ep-title');
        const bulkTitleInput = document.getElementById('bulk-default-title');
        if (textareaId === 'ep-title' && bulkTitleInput) {
            bulkTitleInput.value = title;
        } else if (textareaId === 'bulk-default-title' && singleTitleInput) {
            singleTitleInput.value = title;
        }
    } catch (err) {
        showToast(err.message, 'error');
    }
}

async function savePinnedComment() {
    const input = document.getElementById('pinned-comment');
    if (!input) return;
    const text = input.value.trim();
    try {
        await api('PUT', `/api/accounts/${CURRENT_ACCOUNT}/pinned-comment`, { pinned_comment: text });
        showToast(text ? 'Pinned comment saved!' : 'Auto-comment disabled.', 'success');
    } catch (err) {
        showToast(err.message, 'error');
    }
}

function toggleEpisodeSort() {
    const list = document.getElementById('episodeList');
    if (!list) return;
    const items = Array.from(list.querySelectorAll('.episode-item'));
    if (items.length <= 1) return;
    
    const isNewestFirst = localStorage.getItem('episodeSortNewestFirst') === 'true';
    const newOrder = !isNewestFirst;
    localStorage.setItem('episodeSortNewestFirst', newOrder);
    
    updateEpisodeSortUI(newOrder);
}

function updateEpisodeSortUI(newestFirst) {
    const list = document.getElementById('episodeList');
    const btn = document.getElementById('btn-sort-toggle');
    if (!list) return;
    
    const items = Array.from(list.querySelectorAll('.episode-item'));
    if (items.length <= 1) {
        if (btn) {
            btn.innerHTML = newestFirst ? '🔄 Sort: Newest First' : '🔄 Sort: Oldest First';
        }
        return;
    }
    
    items.sort((a, b) => {
        const posA = parseInt(a.dataset.id || 0, 10);
        const posB = parseInt(b.dataset.id || 0, 10);
        return newestFirst ? posB - posA : posA - posB;
    });
    
    // Clear and append in sorted order
    items.forEach(item => list.appendChild(item));
    
    if (btn) {
        btn.innerHTML = newestFirst ? '🔄 Sort: Newest First' : '🔄 Sort: Oldest First';
    }
}

function getRecommendedTimes() {
    const now = new Date();
    const times = [];
    
    const today = new Date();
    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    
    const hours = [10, 14, 18, 22]; // 10 AM, 2 PM, 6 PM, 10 PM
    const labels = ["10AM", "2PM", "6PM", "10PM"];
    
    // Add today's future times
    hours.forEach((h, idx) => {
        const d = new Date(today);
        d.setHours(h, 0, 0, 0);
        if (d > now) {
            times.push({
                label: `Today ${labels[idx]}`,
                value: d
            });
        }
    });
    
    // Add tomorrow's times
    hours.forEach((h, idx) => {
        const d = new Date(tomorrow);
        d.setHours(h, 0, 0, 0);
        times.push({
            label: `Tom. ${labels[idx]}`,
            value: d
        });
    });
    
    return times;
}

function getRecommendedTimesHTML() {
    const presets = getRecommendedTimes();
    return presets.map(p => {
        const localStr = toDatetimeLocalString(p.value);
        return `<button type="button" class="time-preset-btn" data-time="${localStr}" onclick="setRowTime(this)">${p.label}</button>`;
    }).join(' ');
}

function setRowTime(btn) {
    const row = btn.closest('tr');
    const input = row.querySelector('.file-schedule-input');
    if (input) {
        input.value = btn.dataset.time;
    }
}

function removeBulkRow(btn) {
    const row = btn.closest('tr');
    if (row) {
        row.remove();
        const tableBody = document.getElementById('bulkFilesTableBody');
        const submitBtn = document.getElementById('bulkAddSubmitBtn');
        const container = document.getElementById('bulkFilesContainer');
        if (tableBody && submitBtn) {
            const rows = tableBody.querySelectorAll('.bulk-file-row');
            submitBtn.disabled = (rows.length === 0);
            if (rows.length === 0 && container) {
                container.style.display = 'none';
            }
        }
    }
}

function setupDropZone(dropZoneId, inputId) {
    const zone = document.getElementById(dropZoneId);
    const input = document.getElementById(inputId);
    if (!zone || !input) return;

    zone.addEventListener('dragover', (e) => {
        e.preventDefault();
        zone.classList.add('dragover');
    });

    zone.addEventListener('dragleave', () => {
        zone.classList.remove('dragover');
    });

    zone.addEventListener('drop', async (e) => {
        e.preventDefault();
        zone.classList.remove('dragover');

        const files = e.dataTransfer.files;
        if (files.length > 0) {
            const file = files[0];

            // Upload the file and get the server path
            const formData = new FormData();
            formData.append('file', file);

            try {
                const res = await fetch('/api/upload', {
                    method: 'POST',
                    body: formData,
                });

                if (res.ok) {
                    const data = await res.json();
                    input.value = data.filepath;
                    showToast(`File uploaded: ${data.filename}`, 'success');
                } else {
                    showToast('File upload failed', 'error');
                }
            } catch (err) {
                showToast('File upload failed: ' + err.message, 'error');
            }
        }
    });

    zone.addEventListener('click', () => {
        // Create a hidden file input to trigger file picker
        const fileInput = document.createElement('input');
        fileInput.type = 'file';
        fileInput.accept = 'video/*';
        fileInput.onchange = async () => {
            const file = fileInput.files[0];
            if (!file) return;

            const formData = new FormData();
            formData.append('file', file);

            try {
                const res = await fetch('/api/upload', { method: 'POST', body: formData });
                if (res.ok) {
                    const data = await res.json();
                    input.value = data.filepath;
                    showToast(`File uploaded: ${data.filename}`, 'success');
                }
            } catch (err) {
                showToast('Upload failed', 'error');
            }
        };
        fileInput.click();
    });
}

function setupBulkDropZone() {
    const zone = document.getElementById('bulkDropZone');
    if (!zone) return;
    
    const tableBody = document.getElementById('bulkFilesTableBody');
    const container = document.getElementById('bulkFilesContainer');
    const submitBtn = document.getElementById('bulkAddSubmitBtn');
    
    let activeUploads = 0;
    
    const triggerUpload = async (file) => {
        activeUploads++;
        submitBtn.disabled = true;
        
        const rowId = 'bulk-row-' + Math.random().toString(36).substr(2, 9);
        const tr = document.createElement('tr');
        tr.id = rowId;
        tr.className = 'bulk-file-row';
        
        const defaultTitle = document.getElementById('bulk-default-title').value;
        const recTimesHtml = getRecommendedTimesHTML();
        
        tr.innerHTML = `
            <td>
                <span class="file-name-display" style="font-weight: 600;">${escapeHtml(file.name)} (Uploading...)</span>
                <input type="hidden" class="file-path-input" value="">
                <div class="progress-bar" style="margin-top: 0.25rem;"><div class="progress-fill" style="width: 10%;"></div></div>
            </td>
            <td>
                <textarea class="file-title-input" rows="2" style="width: 100%; min-width: 200px;" disabled>${escapeHtml(defaultTitle)}</textarea>
            </td>
            <td>
                <div style="display: flex; flex-direction: column; gap: 0.25rem;">
                    <input type="datetime-local" class="file-schedule-input" style="padding: 0.4rem 0.6rem; font-size: 0.85rem;" disabled>
                    <div class="recommended-times" style="opacity: 0.5; pointer-events: none; display: flex; flex-wrap: wrap; gap: 0.25rem; margin-top: 0.25rem;">
                        ${recTimesHtml}
                    </div>
                </div>
            </td>
            <td style="text-align: center; vertical-align: middle;">
                <button type="button" class="btn btn-danger btn-xs" onclick="removeBulkRow(this)" disabled>✕</button>
            </td>
        `;
        
        tableBody.appendChild(tr);
        container.style.display = 'block';
        
        const formData = new FormData();
        formData.append('file', file);
        
        try {
            const res = await fetch('/api/upload', {
                method: 'POST',
                body: formData
            });
            
            if (res.ok) {
                const data = await res.json();
                const rowEl = document.getElementById(rowId);
                if (rowEl) {
                    rowEl.querySelector('.file-name-display').textContent = data.filename;
                    rowEl.querySelector('.file-path-input').value = data.filepath;
                    rowEl.querySelector('.progress-bar').remove();
                    rowEl.querySelector('.file-title-input').disabled = false;
                    rowEl.querySelector('.file-schedule-input').disabled = false;
                    rowEl.querySelector('.recommended-times').style.opacity = '1';
                    rowEl.querySelector('.recommended-times').style.pointerEvents = 'auto';
                    rowEl.querySelector('.btn-danger').disabled = false;
                }
            } else {
                throw new Error('Upload failed');
            }
        } catch (err) {
            showToast(`Upload failed for ${file.name}: ${err.message}`, 'error');
            const rowEl = document.getElementById(rowId);
            if (rowEl) rowEl.remove();
        } finally {
            activeUploads--;
            if (activeUploads === 0) {
                const rows = tableBody.querySelectorAll('.bulk-file-row');
                submitBtn.disabled = (rows.length === 0);
            }
        }
    };
    
    zone.addEventListener('dragover', (e) => {
        e.preventDefault();
        zone.classList.add('dragover');
    });
    
    zone.addEventListener('dragleave', () => {
        zone.classList.remove('dragover');
    });
    
    zone.addEventListener('drop', async (e) => {
        e.preventDefault();
        zone.classList.remove('dragover');
        
        const files = e.dataTransfer.files;
        if (files.length > 0) {
            for (let i = 0; i < files.length; i++) {
                if (files[i].type.startsWith('video/')) {
                    triggerUpload(files[i]);
                } else {
                    showToast(`Skipped ${files[i].name} (not a video)`, 'warning');
                }
            }
        }
    });
    
    zone.addEventListener('click', () => {
        const fileInput = document.createElement('input');
        fileInput.type = 'file';
        fileInput.accept = 'video/*';
        fileInput.multiple = true;
        fileInput.onchange = async () => {
            const files = fileInput.files;
            if (files.length > 0) {
                for (let i = 0; i < files.length; i++) {
                    triggerUpload(files[i]);
                }
            }
        };
        fileInput.click();
    });
}

async function handleBulkAddV2(e, accountId) {
    e.preventDefault();
    const tableBody = document.getElementById('bulkFilesTableBody');
    if (!tableBody) return false;
    
    const rows = tableBody.querySelectorAll('.bulk-file-row');
    if (rows.length === 0) {
        showToast('Please add at least one video file', 'error');
        return false;
    }
    
    const episodes = [];
    for (const row of rows) {
        const filepath = row.querySelector('.file-path-input').value;
        const title = row.querySelector('.file-title-input').value.trim();
        const scheduleInput = row.querySelector('.file-schedule-input');
        
        if (!filepath) {
            showToast('Some files are still uploading, please wait', 'warning');
            return false;
        }
        
        let scheduled_start_at = null;
        if (scheduleInput && scheduleInput.value) {
            const dateStr = scheduleInput.value + "+05:30";
            const localDate = new Date(dateStr);
            scheduled_start_at = localDate.toISOString();
        }
        
        episodes.push({
            source: filepath,
            source_type: 'local',
            title: title,
            scheduled_start_at: scheduled_start_at
        });
    }
    
    const submitBtn = document.getElementById('bulkAddSubmitBtn');
    if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = '⏳ Adding...';
    }
    
    try {
        const result = await api('POST', `/api/accounts/${accountId}/episodes/bulk-v2`, { episodes });
        showToast(result.detail, 'success');
        hideModal('bulkAddModal');
        setTimeout(() => location.reload(), 500);
    } catch (err) {
        showToast(err.message, 'error');
        if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.textContent = 'Add All';
        }
    }
    return false;
}

// ═══════════════════════════════════════════════════════════════════
// Utilities
// ═══════════════════════════════════════════════════════════════════

function formatCountdown(isoString) {
    if (!isoString) return '—';

    let parsed = isoString;
    if (!parsed.endsWith('Z') && !parsed.includes('+')) {
        parsed += 'Z';
    }
    const target = new Date(parsed);
    const now = new Date();
    const diff = target - now;

    if (diff <= 0) return 'now';

    const hours = Math.floor(diff / 3600000);
    const mins = Math.floor((diff % 3600000) / 60000);
    const secs = Math.floor((diff % 60000) / 1000);

    if (hours > 0) return `${hours}h ${mins}m`;
    if (mins > 0) return `${mins}m ${secs}s`;
    return `${secs}s`;
}

function updateCountdowns() {
    document.querySelectorAll('[data-target-time]').forEach(el => {
        const target = el.getAttribute('data-target-time');
        if (!target) {
            el.textContent = '—';
            return;
        }
        el.textContent = formatCountdown(target);
    });
}

function formatTime(isoString) {
    if (!isoString) return '';
    const d = new Date(isoString);
    return d.toLocaleTimeString('en-US', {
        timeZone: 'Asia/Kolkata',
        hour: '2-digit',
        minute: '2-digit',
        hour12: true
    });
}

function cleanLogMessage(msg) {
    if (!msg) return '';
    let clean = msg.replace(/\s+/g, ' ').trim();
    if (clean.length > 120) {
        return clean.substring(0, 117) + '...';
    }
    return clean;
}

function formatLocalTime(date) {
    return date.toLocaleString('en-US', {
        timeZone: 'Asia/Kolkata',
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        hour12: true
    });
}

function toDatetimeLocalString(date) {
    const formatter = new Intl.DateTimeFormat('en-US', {
        timeZone: 'Asia/Kolkata',
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hourCycle: 'h23'
    });
    
    const parts = formatter.formatToParts(date);
    const partMap = {};
    parts.forEach(p => partMap[p.type] = p.value);
    
    return `${partMap.year}-${partMap.month}-${partMap.day}T${partMap.hour}:${partMap.minute}`;
}

function updateClock() {
    const el = document.getElementById('headerTime');
    if (el) {
        el.textContent = new Date().toLocaleTimeString('en-US', {
            timeZone: 'Asia/Kolkata',
            hour: '2-digit',
            minute: '2-digit',
            second: '2-digit',
            hour12: true
        });
    }
}

function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}

/**
 * Convert UTC date strings in schedule-info spans to local time display.
 */
function formatScheduleDates() {
    document.querySelectorAll('.schedule-start-utc').forEach(el => {
        const utc = el.dataset.utc;
        if (utc) {
            const d = new Date(utc + 'Z'); // treat as UTC
            el.textContent = formatLocalTime(d);
        }
    });
    document.querySelectorAll('.schedule-end-utc').forEach(el => {
        const utc = el.dataset.utc;
        if (utc) {
            const d = new Date(utc + 'Z');
            el.textContent = formatLocalTime(d);
        }
    });
}

// Collapsible titles in episode queue
function toggleTitle(btn) {
    const titleEl = btn.previousElementSibling;
    if (!titleEl) return;
    
    if (titleEl.classList.contains('collapsed')) {
        // Expand
        titleEl.style.maxHeight = titleEl.scrollHeight + 'px';
        titleEl.classList.remove('collapsed');
        btn.textContent = 'Show Less';
        setTimeout(() => {
            if (!titleEl.classList.contains('collapsed')) {
                titleEl.style.maxHeight = 'none';
            }
        }, 300);
    } else {
        // Collapse
        titleEl.style.maxHeight = titleEl.scrollHeight + 'px';
        titleEl.offsetHeight; // Force reflow
        titleEl.classList.add('collapsed');
        titleEl.style.maxHeight = '';
        btn.textContent = 'Show More';
    }
}

function initViewMoreToggles() {
    document.querySelectorAll('.episode-title').forEach(titleEl => {
        // Clear manual heights to check natural collapsed height
        titleEl.style.maxHeight = '';
        titleEl.classList.add('collapsed');
        
        const isOverflowing = titleEl.scrollHeight > titleEl.offsetHeight + 6;
        const toggleBtn = titleEl.nextElementSibling;
        
        if (toggleBtn && toggleBtn.classList.contains('view-more-toggle')) {
            if (isOverflowing) {
                toggleBtn.style.display = 'inline-block';
            } else {
                toggleBtn.style.display = 'none';
            }
        }
    });
}

document.addEventListener('DOMContentLoaded', () => {
    initViewMoreToggles();
    // Also format schedule dates on load
    if (typeof formatScheduleDates === 'function') {
        formatScheduleDates();
    }

    // Start countdown updates every second
    updateCountdowns();
    setInterval(updateCountdowns, 1000);

    // Apply sort preferences on load
    const isNewestFirst = localStorage.getItem('episodeSortNewestFirst') === 'true';
    updateEpisodeSortUI(isNewestFirst);

    // Delegated click handler for schedule buttons (avoids quote-escaping issues)
    document.addEventListener('click', (e) => {
        const btn = e.target.closest('.schedule-btn');
        if (btn) {
            const accountId = btn.dataset.accountId;
            const episodeId = parseInt(btn.dataset.episodeId, 10);
            const episodeTitle = btn.dataset.episodeTitle;
            const scheduledStart = btn.dataset.scheduledStart;
            showScheduleModal(accountId, episodeId, episodeTitle, scheduledStart);
        }
    });
});
