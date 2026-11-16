export default function PatientSelector({ patients, value, onChange, disabled }) {
  return <label className="patient">Patient
    <select value={value} onChange={event => onChange(event.target.value)} disabled={disabled}>
      <option value="">Select patient</option>
      {patients.map(patient => <option key={patient.id} value={patient.id}>{patient.label || patient.id}</option>)}
    </select>
  </label>;
}
