"""
Read one raw patient export into time/glucose columns for segmentation

The filename selects Medtronic or Freestyle. No files are written in this util.
"""
from pathlib import Path

import csv
import pandas as pd

# ---- Configuration ---------------------------------------------------------
MEDTRONIC_GLUCOSE = "Sensor Glucose (mg/dL)"
FREESTYLE_GLUCOSE = "Histórico glucosa (mg/dL)"
DELIMITER = ";"
# ----------------------------------------------------------------------------



def detect_format(input_path):
    """Use only the base file name, case-insensitive, reject unknown or ambiguous names."""
    name = Path(input_path).name.lower()
    medtronic = "medtronic" in name
    freestyle = "freestyle" in name or "free_style" in name
    if medtronic and freestyle:
        raise ValueError(f"Ambiguous filename (both formats): {input_path}")
    if not medtronic and not freestyle:
        raise ValueError(f"Unknown filename (neither format): {input_path}")
    
    return "medtronic" if medtronic else "freestyle"

def read_medtronic(path):
    """Find the Sensor table by its marker and return a DataFrame with time and glucose columns."""
    records = []
    section = None
    header = None
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, delimiter=DELIMITER)
        for cells in reader:
            cells = [cell.strip() for cell in cells]