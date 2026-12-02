set -e
mkdir -p prev
git fetch -q --depth 1 origin job-out/hot-data
git archive FETCH_HEAD | tar -x -C prev
python research/fetch_hot.py out boards prev
