import { Pause, Play, Radio } from 'lucide-react';
import { SPEEDS } from '../hooks/useLive.js';

const STATUS_TEXT = {
  idle: '',
  loading: 'Loading live readings…',
  ready: 'Ready: plays the newer readings through the flagging API, one at a time.',
  playing: 'Sending readings to the API…',
  paused: 'Paused.',
  done: 'All live readings have been played.',
  empty: 'No newer readings for this patient.',
};

// Play / pause the live replay and pick its speed.
export default function LiveControls({ live }) {
  const { status, played, total, speed, setSpeed, play, pause, error } = live;
  const playing = status === 'playing';
  const canPlay = ['ready', 'paused', 'error'].includes(status) && played < total;
  const percent = total ? Math.round((played / total) * 100) : 0;

  return (
    <section className="window-toolbar live-toolbar" aria-label="Live data replay">
      <div className="live-info">
        <span className="window-label">
          <Radio size={15} aria-hidden="true" className={playing ? 'live-dot on' : 'live-dot'} /> Live data
        </span>
        <span className="live-status" role="status">
          {status === 'error' ? <span className="live-error">{error}</span> : STATUS_TEXT[status]}
          {total > 0 && ` ${played} of ${total} readings sent.`}
        </span>
        {total > 0 && (
          <div className="live-progress" aria-hidden="true"><span style={{ width: `${percent}%` }} /></div>
        )}
      </div>
      <div className="time-window live-buttons">
        {playing ? (
          <button type="button" className="active" onClick={pause}><Pause size={14} aria-hidden="true" /> Pause</button>
        ) : (
          <button type="button" className="active" onClick={play} disabled={!canPlay}>
            <Play size={14} aria-hidden="true" /> {played > 0 && status !== 'done' ? 'Resume' : 'Play'}
          </button>
        )}
        {Object.entries(SPEEDS).map(([key, option]) => (
          <button key={key} type="button" className={speed === key ? 'selected' : ''} onClick={() => setSpeed(key)}
            aria-pressed={speed === key} disabled={status === 'empty' || status === 'done'}>
            {option.label}
          </button>
        ))}
      </div>
    </section>
  );
}
