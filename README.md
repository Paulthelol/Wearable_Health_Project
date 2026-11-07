# Wearable_Health_Project
Senior Computer Science Project

## Training the alternate 30-minute TCN

The original TCN predicts six readings ahead. To train a separate variant using
a 30-minute target, run this from the repository root after normalizing and
segmenting the CGM files:

```powershell
python utils/normalize_cgm.py
python utils/segment_datasets.py
python utils/tcn_training_fallback.py --patients "23,11,24,21,22,18,2,15"
```

The alternate variant selects the nearest glucose reading to 30 minutes after
the last input reading, within ±2 minutes. If no reading from the same
continuous segment matches, its **training label** is set to the last glucose
value in the input window. Validation and test metrics are calculated only for
windows with an observed target, so synthetic fallback labels are not treated
as ground truth during scoring. The script compares the new model, the saved
original TCN, and a persistence baseline on the same observed 30-minute
validation and test windows.

The new model is saved separately as
`models/tcn_model_persistence_fallback.pt`, with its matching scaler and
configuration JSON. It does not overwrite the original `models/tcn_model.pt`
artifacts. PyTorch is required; for a CPU-only Windows install, use:

```powershell
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
```
