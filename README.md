# Đồ án VoIP và KNN

Kho này chứa phần mã nguồn đã duyệt của đồ án VoIP. `dashboard/` gồm 38 tệp VoIPDesk, cấu hình và tài liệu chạy, assets, kiểm thử và hai tệp thống kê DEV đã qua rà soát. Các thành phần còn lại là hai notebook Kaggle và ba tệp dùng để đối chiếu suy luận Python/C++.

| Tài nguyên | Công dụng |
|---|---|
| [VoIPDesk](dashboard/README.md) | Xem hướng dẫn cài môi trường và ghép dữ liệu, mô hình, trạng thái runtime theo đúng vị trí. Thu trực tiếp cần bộ thu và VM của môi trường lab được cấp quyền. |
| [Notebook đối chứng KNN, RF, XGBoost](machine_learning/notebooks/comparison/Doi_chung_KNN_RF_XGB.ipynb) | Đối chứng hồi cứu với các tệp `voip_dev_125.csv`, `voip_s08_s09_24.csv` và `quy_uoc_voip_1911.json` đúng SHA-256 theo notebook. |
| [Notebook KNN V3](machine_learning/notebooks/v3/Kaggle_KNN_200_GPU.ipynb) | Dùng dữ liệu DEV Growth đúng phiên bản và môi trường GPU/CuPy theo hướng dẫn trong notebook. |
| [Python/C++](knn_cpp/) | `knn_common.py`, `knn_v2.cpp` và `verify_cpp_v2.py` dùng để kiểm tra đối sánh với model và cửa sổ được cấp quyền. |

## Dữ liệu chờ duyệt

Thư mục chuẩn bị dữ liệu trên máy là `E:\DATT_VoIP_cua_Huong\02_Google_Drive_Release`. Chưa có liên kết Google Drive. Tập dữ liệu, tệp model dùng khi chạy, PCAP, log và tệp chứa thông tin truy cập lưu cục bộ. Dùng một bản làm việc riêng khi ghép dữ liệu runtime theo hướng dẫn VoIPDesk.
