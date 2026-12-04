export default function PatientSelector({ patients, value, onChange, disabled }) {
  return (
    <select id="patient-selector" value={value} onChange={event => onChange(event.target.value)} disabled={disabled}>
      {!patients.length && <option value="">Select patient</option>}
      {patients.map(patient => (
        <option key={patient.id} value={patient.id}>{patient.label || patient.id}</option>
      ))}
    </select>
  );
}
