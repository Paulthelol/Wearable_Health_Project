# Wearable_Health_Project
Senior Computer Science Project


Data scripts can be run from the repo root using the scripts below. Running the scripts without arguments will use default routes (this is preferred for most use cases) Use `--help` on any
of these scripts to see its arguments.

| Script | Path arguments |
| --- | --- |
| `pipeline.py` | `-i`/`--input`, `-o`/`--output`, `--reports` |
| `utils/normalize_cgm.py` | `-i`/`--input`, `-o`/`--output`, `--reports` |
| `utils/normalize_fitbit.py` | `-i`/`--input`, `-o`/`--output`, `--reports` |
| `utils/align_datasets.py` | `--cgm-input`, `--fitbit-input`, `-o`/`--output`, `--reports` |
| `utils/segment_datasets.py` | `-i`/`--input`, `-o`/`--output`, `--reports` |
| `utils/process_datasets.py` | `-i`/`--input`, `-o`/`--output` |
| `utils/split_datasets.py` | `-i`/`--input`, `-o`/`--output` |
| `app/flagging/flagging.py` | `-i`/`--input`, `-o`/`--output`; positional `input_dir output_dir` also supported |

Example shown below:

```sh
python pipeline.py -i "datasets/rawData" -o "datasets/processedData" --reports "datasets/reports"
python utils/process_datasets.py --input "datasets/initialData" --output "datasets/processedData"
python utils/split_datasets.py --input "datasets/initialData" --output "datasets/processedData"
python app/flagging/flagging.py -i "datasets/initialData" -o "datasets/processedData/flags"
```

The pipeline creates `cgm`, `fitbit`, `alignedData`, and `segmentedData`
subdirectories under its output and reports directories. Splitting creates
`trainingData` and `testingData` under its output directory.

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
