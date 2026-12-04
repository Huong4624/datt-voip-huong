# VoIPDesk

Bản này lấy mã từ thư mục VoIPDesk_AllCalls_20261115 được dùng trong bảng nguồn ngày 18-11. Mã thừa kế release VOIPDESK_ALLCALLS_20261115_1 và có phần hiển thị S04/S05/V3 cập nhật. Hình 4.15 mô tả luồng Windows collector, publisher, cổng nhận VM, SQLite và Streamlit. Giám sát trực tiếp dùng KNN V2 đã khóa. Trang nghiên cứu có thể nạp kết quả V3 đã chấm ngoại tuyến.

## Cấu trúc

- `app.py`, `monitor_ui.py`, `research_ui.py`, `analytics_ui.py` và các mô-đun cùng cấp triển khai giao diện, lưu trữ, phân tích và suy luận.
- `assets/style.html` chứa CSS của nguồn. Hai SVG là tài nguyên giao diện. Giao diện Streamlit không có gói build JavaScript riêng.
- `requirements.txt` giữ các phiên bản thư viện của bản nguồn. `Start-Web.ps1` và thư mục `deploy/` là điểm vào và công cụ triển khai gốc. `windows/` cấu hình lớp kết nối môi trường lab qua tham số.
- `../knn_cpp/` có C++ và tập lệnh đối chiếu riêng.

## Dựng bản làm việc cục bộ

Đặt dữ liệu vào một bản làm việc riêng cùng cấu trúc mã nguồn. Cây dưới `05_Restricted_Review/dashboard/runtime/` có đường dẫn đích tương đối từ thư mục dashboard. Với phạm vi phục hồi lịch sử, đặt các tệp `data/` và `KE_HOACH_BO_SUNG_20_CUOC.json` theo cây đó. Có thể đặt biến `VOIP_DB` trỏ đến bản sao làm việc của cơ sở dữ liệu. Cấu hình trực tiếp cần `VOIP_V2_ROOT` trỏ tới bộ thu đã được phép.

| Tệp đã gom | Đường dẫn cần thiết trong bản làm việc |
|---|---|
| `05_Restricted_Review/ML/Models/V2/model_v2.json` | `models/v2_frozen/model_v2.json` |
| `05_Restricted_Review/ML/Models/V1/frozen_v1_model.json` | `models/v2_frozen/frozen_v1_model.json`, và `data/knn_model.json` khi dùng giao diện/phân tích V1 |
| `02_Google_Drive_Release/05_Trained_Models/V2/FREEZE.json` | `models/v2_frozen/FREEZE.json` |
| `02_Google_Drive_Release/04_Dataset/Processed/quality_policy.json` | `models/v2_frozen/quality_policy.json` |

Bộ tải mô hình đối chiếu SHA-256 theo `FREEZE.json`. Dùng đúng các bản mô hình gốc ở khu vực cục bộ hạn chế khi tái lập dashboard. Khi được phép chuẩn bị môi trường riêng, điểm vào Windows có sẵn là `Start-Web.ps1`. Bộ cài gốc ghim Streamlit 1.50.0. Khi chỉ cần đối chiếu kết quả V3, dùng bộ kết quả S08/S09 đã có trong danh mục Drive.

Các kiểm thử dựa trên kho mẫu, mô hình gốc và ZIP minh chứng cục bộ. Để kiểm tra parity từ bộ test dashboard, thêm thư mục `knn_cpp` vào `PYTHONPATH`, vì `test_research.py` dùng mô-đun `knn_common` được đóng gói ở đó.

Đã đọc tĩnh các mô-đun, cấu hình và tài nguyên. Chưa chạy dashboard, trình cài hoặc bộ kiểm thử trong lượt bàn giao.
