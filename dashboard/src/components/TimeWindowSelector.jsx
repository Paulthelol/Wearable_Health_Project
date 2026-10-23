export default function TimeWindowSelector({ hours, onChange }) {
  return (
    <div className="time-window">
      {[24, 12, 6, 3].map((option) => (
        <button
          key={option}
          type="button"
          className={hours === option ? 'active' : ''}
          onClick={() => onChange(option)}
        >
          {option}h
        </button>
      ))}
    </div>
  );
}
