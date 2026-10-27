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
