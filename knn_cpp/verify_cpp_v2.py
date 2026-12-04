"""Compile or check the C++ inference executable against Python predictions."""

import argparse
import csv
import math
from pathlib import Path
import subprocess
import tempfile

from knn_common import FEATURES, measurement, predict_portable, read_csv, read_json, require, sha_file, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model',type=Path,required=True)
    parser.add_argument('--model-csv',type=Path,required=True)
    parser.add_argument('--windows',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--binary',type=Path)
    args = parser.parse_args()
    input_rows = read_csv(args.windows)
    model = read_json(args.model)
    rows = [measurement(row) for row in input_rows]
    examples = rows + [[math.nan,20,100],[0,-1,100],[0,20,math.inf]]
    expected = [predict_portable(model,row) for row in examples]
    source = Path(__file__).with_name('knn_v2.cpp')
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        binary = args.binary.resolve() if args.binary else root/'knn_v2.exe'
        compiler = None
        if not args.binary:
            compiler = subprocess.check_output(['g++','--version'],text=True).splitlines()[0]
            subprocess.run(['g++','-std=c++17','-O2','-ffp-contract=off',str(source),'-o',str(binary)],check=True)
        with (root/'features.csv').open('w',encoding='ascii',newline='') as handle:
            writer=csv.writer(handle)
            writer.writerow(FEATURES)
            writer.writerows(examples)
        result = subprocess.check_output([str(binary),str(args.model_csv.resolve()),str(root/'features.csv')],text=True).splitlines()
        require(result and result[0]=='prediction','Unexpected C++ output')
        difference = [{'index':i,'python':a,'cpp':b} for i,(a,b) in enumerate(zip(expected,result[1:])) if a!=b]
        passed = not difference and len(result)-1==len(expected)
        report = {'result':'PASS' if passed else 'FAIL','model_id':model['model_id'],'k':model['k'],
                  'real_windows':len(rows),'invalid_examples':3,'matched':sum(a==b for a,b in zip(expected,result[1:])),
                  'rows_compared':len(expected),'cpp_output_rows':len(result)-1,'differences':difference,
                  'scope':'Python and C++ agreement for the same model and features',
                  'compiler':compiler,'source_sha256':sha_file(source),'binary_sha256':sha_file(binary),
                  'model_sha256':sha_file(args.model),'model_csv_sha256':sha_file(args.model_csv),'windows_sha256':sha_file(args.windows)}
        write_json(args.report,report)
    print('CPP_PARITY',report['result'],f"{report['matched']}/{report['rows_compared']}")
    return 0 if passed else 1


if __name__=='__main__':
    raise SystemExit(main())
