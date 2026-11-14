# Wearable_Health_Project
Senior Computer Science Project


Data scripts can be run from the repo root using the scripts below. Running the scripts without arguments will use default routes (this is preferred for most use cases) Use `--help` on any
of these scripts to see its arguments.

| Script | Path arguments |
| --- | --- |
| `pipeline.py` | `--input`, `--output`, `--reports` |
| `utils/normalize_cgm.py` | `--input`, `--output`, `--reports` |
| `utils/normalize_fitbit.py` | `--input`, `--output`, `--reports` |
| `utils/align_datasets.py` | `--cgm-input`, `--fitbit-input`, `--output`, `--reports` |
| `utils/segment_datasets.py` | `--input`, `--output`, `--reports` |
| `utils/process_datasets.py` | `--input`, `--output` |
| `utils/split_datasets.py` | `--input`, `--output` |
| `app/flagging/flagging.py` | Existing positional arguments: `input_dir output_dir` |

Example shown below:

```sh
python pipeline.py --input "datasets/rawData" --output "datasets/processedData" --reports "datasets/reports"
python utils/process_datasets.py --input "datasets/initialData" --output "datasets/processedData"
python utils/split_datasets.py --input "datasets/initialData" --output "datasets/processedData"
python app/flagging/flagging.py "datasets/initialData" "datasets/processedData/flags"
```

The pipeline creates `cgm`, `fitbit`, `alignedData`, and `segmentedData`
subdirectories under its output and reports directories. Splitting creates
`trainingData` and `testingData` under its output directory.