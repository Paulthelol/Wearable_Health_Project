import { SPEEDS } from '../hooks/useLive.js';

export default function LiveControls({ live }) {
  const { status, played, total, speed, setSpeed, play, pause, error } = live;
  const playing = status === 'playing';
  const canPlay = ['ready', 'paused', 'error'].includes(status) && played < total;
  const progress = total ? `${playing ? 'Playing · ' : ''}${played} of ${total} readings` : 'No queued readings';

  return (
    <section className="replay" aria-label="Live replay controls">
      <div className="replay-meta">
        <strong>Live replay</strong>
        <span className="small muted" role="status">
          {status === 'loading' ? 'Loading live readings…' : error || progress}
        </span>
        <progress aria-label="Replay progress" max={total || 1} value={played} />
      </div>
      <div className="control-group">
        <label className="control-label" htmlFor="replay-speed">Speed</label>
        <select id="replay-speed" value={speed} onChange={event => setSpeed(event.target.value)}>
          {Object.entries(SPEEDS).map(([key, option]) => <option key={key} value={key}>{option.label}</option>)}
        </select>
        <button type="button" className="primary" onClick={playing ? pause : play} disabled={!playing && !canPlay}>
          {playing ? 'Pause' : played > 0 && played < total ? 'Resume' : 'Play'}
        </button>
      </div>
    </section>
  );
}
