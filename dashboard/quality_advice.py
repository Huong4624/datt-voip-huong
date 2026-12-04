"""Turn measured VoIP windows into checks an operator can perform."""

from collections import Counter
import json

from core import BASE, FEATURES, LABELS, finite


FEATURE_NAMES = dict(zip(FEATURES, ('Mất gói (%)', 'Jitter p95 (ms)', 'Trễ tap p95 (ms)')))
POLICY_FIELDS = ('loss_pct', 'jitter_p95_ms', 'tap_delay_p95_ms')
SIGNALS = dict(zip(FEATURES, (('Mất gói', '%'), ('Jitter cao', 'ms'), ('Trễ cao', 'ms'))))
CHECKS = {
    FEATURES[1]: 'Đối chiếu DSCP EF, độ dài hàng đợi thoại và tải CPU trong cùng cửa sổ.',
    FEATURES[2]: 'Đối chiếu backlog WAN, đường qua PBX và mốc bắt gói ở hai đầu.',
}
RECHECK = 'Đo lại cùng tuyến và mức tải, rồi so sánh ba chỉ số ở cùng pha tải.'


def reference_policy():
    path = BASE / 'models/v2_frozen/quality_policy.json'
    return json.loads(path.read_text(encoding='utf-8'))


def usable(row):
    return all(finite(row.get(key)) and row[key] >= 0 for key in FEATURES) and row[FEATURES[0]] <= 100


def loss_action(mode, load_kbps):
    check = 'Kiểm tra gói rơi ở cổng WAN và DSCP EF của luồng RTP.'
    trial = {'A': 'B', 'C': 'D'}.get(mode)
    if trial and finite(load_kbps) and load_kbps > 0:
        return f'{check} Đo đối chứng mode {trial} cùng tuyến và tải để kiểm tra hiệu quả LLQ.'
    if mode in ('B', 'D'):
        return f'{check} So bộ đếm lớp thoại của policy LLQ trước và sau cuộc gọi.'
    return check


def diagnose(rows, mode=None, load_kbps=None, incident_flags=(), trusted=True):
    """A known KNN label or a measured threshold breach can warrant review."""
    if not trusted:
        return [{'title': 'Rà soát phép đo', 'evidence': 'Lượt này đang chờ kiểm tra dữ liệu.',
                 'action': 'Đối chiếu QA, PCAP và RTCP trong hồ sơ cuộc gọi.'}]
    valid = [r for r in rows if r.get('prediction') in LABELS and usable(r)]
    missing = len(rows) - len(valid)
    thresholds = reference_policy()['medium']
    findings = []
    for key, policy_key in zip(FEATURES, POLICY_FIELDS):
        threshold = thresholds[policy_key]
        hits = [r for r in valid if r[key] > threshold]
        if not hits:
            continue
        title, unit = SIGNALS[key]
        worst = max(hits, key=lambda row: row[key])
        directions = ', '.join(
            f'{direction.replace("_to_", " → ")} ({count})'
            for direction, count in Counter(row['direction'] for row in hits).items()
        )
        evidence = (
            f"{len(hits)}/{len(valid)} cửa sổ > {threshold:g} {unit}. "
            f"Cao nhất {worst[key]:.2f} {unit}. Chiều: {directions}."
        )
        action = loss_action(mode, load_kbps) if key == FEATURES[0] else CHECKS[key]
        findings.append({'title': title, 'evidence': evidence, 'action': action})

    if not findings and any(r['prediction'] == 'BAD' for r in valid):
        count = sum(r['prediction'] == 'BAD' for r in valid)
        findings.append({
            'title': 'Kiểm tra cửa sổ Kém',
            'evidence': f'{count}/{len(valid)} cửa sổ được KNN phân loại Kém.',
            'action': 'Mở các cửa sổ Kém để đối chiếu bộ ba chỉ số và nhãn tham chiếu.',
        })
    if findings and incident_flags:
        findings.append({'title': 'Đối chiếu sự kiện router',
                         'evidence': f'{len(incident_flags)} cờ kỹ thuật trong hồ sơ cuộc gọi.',
                         'action': 'Đối chiếu log OSPF/IPsec và bộ đếm router tại thời điểm cửa sổ lỗi.'})
    if missing or not rows:
        findings.append({'title': 'Kiểm tra đầu vào',
                         'evidence': f'{missing} cửa sổ chưa phân loại.' if rows else 'Chưa có cửa sổ thoại.',
                         'action': 'Kiểm tra nguồn bắt gói, RTP hai chiều và ghép gói trong báo cáo QA.'})
    return findings

