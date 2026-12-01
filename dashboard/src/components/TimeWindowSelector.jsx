export default function TimeWindowSelector({ hours, onChange }) {
  return (
    <div className="control-group">
      <span className="control-label" id="window-label">Window</span>
      <div className="segments" role="group" aria-labelledby="window-label">
        {[3, 6, 12, 24].map(option => (
          <button key={option} type="button" aria-pressed={hours === option} onClick={() => onChange(option)}>
            {option}h
          </button>
        ))}
      </div>
    </div>
  );
}
