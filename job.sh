set -e
pip install -q baostock
python research/fetch_bvol_bao.py out 2021-06-01 6/8
