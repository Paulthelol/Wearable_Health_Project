# Wearable_Health_Project
Senior Computer Science Project

## Run the dashboard locally

### Demo mode

Install Node.js and npm, then run the following from the repository root.

```sh
cd dashboard
npm ci
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). The dashboard uses synthetic
data by default. To return to demo mode after using the API, set
`VITE_DATA_SOURCE=mock` in `dashboard/.env.local` and restart the server. Press
`Ctrl+C` in the terminal to stop it.

### Connect the backend

1. From the repository root, activate a Python virtual environment, install the
   dependencies, and start the API. The split script uses the aligned CSVs in
   the repository to create `datasets/processedData/pastData` for history and
   `datasets/processedData/newData` for live replay. See the
   [backend setup guide](api/README.md#getting-started) for virtual environment steps.

   ```sh
   python -m pip install -r requirements.txt
   python utils/split_datasets_last_2_days.py
   python -m uvicorn api.main:app --reload
   ```

2. Copy `dashboard/.env.example` to `dashboard/.env.local` and set
   `VITE_DATA_SOURCE=api`. The default configuration proxies dashboard requests
   to the API on port `8000`.
3. Leave the API running and start the dashboard from `dashboard/` in a second
   terminal with `npm run dev`. Run `npm ci` there first if you skipped the demo
   setup. Restart the dashboard if it was already running, then open
   [http://localhost:5173](http://localhost:5173).

For Gemini-generated summaries, set `GEMINI_API_KEY` in `api/.env.local` before
starting the API. See the [dashboard README](dashboard/README.md) for more
configuration options.

## Data scripts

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

## Training the historical multimodal TCN

Run the following from the repository root, with the Git history available:

```powershell
python utils/tcn_training_multimodal.py
```

The script reads the CGM-Fitbit aligned snapshots from Git commit
`300b9da3d27da7f7fe33878cdc3bdaa1ca8ee649`; it does not overwrite or recreate
the current processed data. Its inputs are glucose, heart rate, steps,
calories, rapid insulin, long insulin, carbohydrate grams, and carbohydrate
portions. The four insulin/carbohydrate channels sum events since the previous
glucose reading within the same continuous segment. A zero value with a
recorded mask of zero means no event was recorded, not proof that no event
occurred. Sensor gaps use a training-set median with a recorded mask. The
scaler is fitted only on the training patients. Other snapshot event fields
have no recorded values in the default training cohort and are not modeled.

The model uses the last 12 glucose readings and their aligned features. A
window is retained only if an observed glucose target occurs in the same
segment within two minutes of 30 minutes ahead; there are no fallback labels.
The same patient split and windows are used for a separately trained
glucose-only TCN and the persistence baseline. Metrics are printed and saved
with the model configuration.

The snapshots' original Fitbit exports are unavailable, so their timezone and
timestamp assumptions cannot be independently verified. The historical
alignment used the latest Fitbit timestamp at or before each CGM timestamp,
within five minutes. Some historical glucose values differ from the current
normalized CGM files; this script consistently uses the snapshot values.
These models are research artifacts, not clinical decision tools.

The script writes new `tcn_model_multimodal` model, scaler, and configuration
files and a `tcn_model_observed_glucose.pt` comparison model in `models`. It
refuses to overwrite existing output files; pass `--output-dir` to choose a
different directory.

To train a separate persistence-fallback variant using the same snapshots and
features, run:

```powershell
python utils/tcn_training_multimodal.py --missing-target persistence
```

For training windows without a same-segment glucose reading within the
30-minute tolerance, the target is the last input glucose value. Validation and
test windows without an observed target are excluded, so early stopping and
metrics use observed targets only. A matching glucose-only model is trained
on the same windows. This option saves separately named
`tcn_model_multimodal_persistence_fallback` artifacts and a
`tcn_model_glucose_persistence_fallback.pt` comparison, leaving the
observed-only models unchanged.
