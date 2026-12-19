"""
data_builder.py — CẢI TIẾN v2.1 (5,000 mẫu unique)
=====================================================
CẢI TIẾN 1: Deduplication trước khi chia Train/Val/Test
CẢI TIẾN 2: Đa dạng hóa / Paraphrase tránh Shortcut Learning
CẢI TIẾN 3: Bổ sung tổ hợp nhãn còn thiếu
CẢI TIẾN 4: Mở rộng sang các miền khác (dịch vụ, đời sống)
CẢI TIẾN 5: Tích hợp pyvi ViTokenizer vào tiền xử lý
"""
import json
import os
import random
from collections import Counter
from config import ORIGINAL_JSON, BERT_DATA_JSON, SENTIMENT_MAP, EMOTION_MAP

# ─────────────────────────────────────────────────────────────────────────────
# CẢI TIẾN 5: Tích hợp pyvi ViTokenizer
# ─────────────────────────────────────────────────────────────────────────────
try:
    from pyvi import ViTokenizer
    USE_PYVI = True
    print("[pyvi] ViTokenizer loaded — sẽ tách từ trước khi lưu dữ liệu.")
except ImportError:
    USE_PYVI = False
    print("[pyvi] Không tìm thấy pyvi — bỏ qua bước tách từ.")

def vi_tokenize(text: str) -> str:
    if USE_PYVI:
        return ViTokenizer.tokenize(text)
    return text

# ─────────────────────────────────────────────────────────────────────────────
# Từ điển đa dạng hóa
# ─────────────────────────────────────────────────────────────────────────────
SUBJECTS = [
    "Tôi", "Mình", "Bạn tôi", "Chúng tôi", "Gia đình tôi", "Người dùng",
    "Anh trai tôi", "Chị gái tôi", "Ba tôi", "Mẹ tôi", "Vợ tôi", "Chồng tôi",
]

PRODUCTS_ELECTRONICS = [
    "sản phẩm", "chiếc tai nghe", "chiếc chuột", "bàn phím", "món hàng",
    "chiếc loa", "camera", "điện thoại", "đồng hồ", "sạc dự phòng",
    "chiếc máy tính bảng", "thiết bị này", "cái loa bluetooth", "chiếc sạc",
    "laptop", "màn hình", "ổ cứng", "usb", "tai nghe true wireless",
    "smartwatch", "máy in", "bộ phát wifi", "chuột không dây", "webcam",
    "bàn phím cơ", "loa vi tính", "màn hình cong", "điện thoại gaming",
]

PRODUCTS_SERVICE = [
    "nhà hàng này", "quán ăn", "khách sạn", "dịch vụ giao hàng",
    "ứng dụng", "app này", "website", "dịch vụ chăm sóc khách hàng",
    "phòng khám", "bệnh viện", "ngân hàng", "siêu thị",
    "cửa hàng", "tiệm cắt tóc", "spa", "gym", "quán cà phê",
    "nhà thuốc", "tiệm sửa xe", "dịch vụ vệ sinh", "dịch vụ sửa chữa",
    "công ty vận chuyển", "dịch vụ streaming", "nền tảng học online",
]

PRODUCTS_LIFE = [
    "cuộc sống", "công việc", "chuyến đi", "buổi học", "buổi họp",
    "bộ phim", "cuốn sách", "bài hát", "sự kiện", "tiệc sinh nhật",
    "kỳ nghỉ", "buổi dã ngoại", "khóa học", "bài kiểm tra",
    "buổi hẹn hò", "chuyến du lịch", "buổi tập thể dục", "bữa tiệc",
    "cuộc thi", "buổi biểu diễn", "hội thảo", "workshop",
]

def pick_product(domain="electronics"):
    if domain == "service":
        return random.choice(PRODUCTS_SERVICE)
    elif domain == "life":
        return random.choice(PRODUCTS_LIFE)
    return random.choice(PRODUCTS_ELECTRONICS)

def pick_subject():
    return random.choice(SUBJECTS)

def make(tpl, sent, emo, domain="electronics", n=1):
    """Sinh n mẫu từ 1 template với ngẫu nhiên subject + product."""
    results = []
    # Tạo tất cả tổ hợp subject x product để tối đa unique
    if domain == "service":
        products = PRODUCTS_SERVICE
    elif domain == "life":
        products = PRODUCTS_LIFE
    else:
        products = PRODUCTS_ELECTRONICS

    seen_local = set()
    attempts = 0
    while len(results) < n and attempts < n * 5:
        attempts += 1
        p = random.choice(products)
        sub = random.choice(SUBJECTS)
        text = tpl.format(p=p, sub=sub)
        text = text[0].upper() + text[1:]
        key = text.strip().lower()
        if key not in seen_local:
            seen_local.add(key)
            results.append((text, sent, emo))
    return results

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 1: RẤT TÍCH CỰC + HẠNH PHÚC
# ─────────────────────────────────────────────────────────────────────────────
def gen_very_pos_happy():
    tpls = [
        "{sub} cực kỳ hài lòng với {p}, vượt xa mọi kỳ vọng!",
        "{p} thật sự xuất sắc, {sub} không thể hài lòng hơn!",
        "Wow, {p} đỉnh quá! {sub} quyết định mua thêm cho cả nhà!",
        "{sub} cảm thấy hạnh phúc lắm khi sở hữu {p} này!",
        "{p} tuyệt vời hơn cả những gì {sub} mong đợi, đáng mua lắm!",
        "Trải nghiệm với {p} quá hoàn hảo, {sub} sẽ giới thiệu cho bạn bè!",
        "{sub} không thể tin được {p} lại chất lượng cao đến vậy!",
        "Mua {p} là quyết định đúng đắn nhất của {sub} trong năm nay!",
        "{p} làm cho {sub} vô cùng hạnh phúc, dùng cực kỳ sướng!",
        "{sub} yêu thích {p} này lắm, chất lượng hoàn toàn xứng đáng!",
        "Đây là {p} tốt nhất mà {sub} từng dùng, quá đáng tiền!",
        "{p} vượt trội về mọi mặt, {sub} quyết định mua thêm 1 cái nữa!",
        "{sub} cảm ơn vì đã mua {p} này, tuyệt vời từng chi tiết nhỏ!",
        "Chất lượng {p} đỉnh của chóp, {sub} cực kỳ ưng ý!",
        "{sub} đã thử nhiều loại nhưng {p} này là xịn nhất từ trước đến nay!",
        "{p} đã thay đổi hoàn toàn trải nghiệm hàng ngày của {sub}!",
        "Không có từ nào khác để nói ngoài 'xuất sắc' về {p} này!",
        "{sub} cực kỳ phấn khích khi nhận được {p}, dùng thử càng mê hơn!",
        "5 sao xứng đáng cho {p}, {sub} hài lòng tuyệt đối!",
        "{p} đẹp, bền, chất — {sub} không có điểm nào để chê cả!",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "rất tích cực", "hạnh phúc", "electronics", 10)
        out += make(tpl, "rất tích cực", "hạnh phúc", "service", 5)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 2: TÍCH CỰC + HẠNH PHÚC
# ─────────────────────────────────────────────────────────────────────────────
def gen_pos_happy():
    tpls = [
        "{sub} hài lòng với {p}, dùng tốt và đáng tiền.",
        "{p} hoạt động ổn định, {sub} thấy xứng đáng với số tiền bỏ ra.",
        "{sub} thích {p} này, thiết kế đẹp và chất lượng tốt.",
        "Mua {p} về dùng thấy ổn, {sub} không có gì phàn nàn cả.",
        "{p} đáp ứng tốt nhu cầu của {sub}, sẽ mua lại lần sau.",
        "{sub} hài lòng vừa đủ với {p}, chất lượng khá tốt cho tầm giá.",
        "{p} tốt hơn {sub} nghĩ, dùng thử 1 tuần thấy ổn hẳn.",
        "{sub} cảm thấy vui khi mua được {p} với giá này.",
        "Chất lượng {p} vượt kỳ vọng một chút, {sub} hài lòng.",
        "{sub} recommend {p} cho ai đang tìm kiếm, dùng tốt lắm!",
        "{p} giao hàng nhanh, đóng gói cẩn thận, {sub} ấn tượng!",
        "{sub} đang dùng {p} được 2 tuần, cảm giác rất tốt.",
        "Tuy không hoàn hảo 100% nhưng {p} vẫn làm {sub} hài lòng.",
        "{p} đẹp hơn trong ảnh, {sub} rất thích!",
        "{sub} không hối hận khi chọn {p} này, dùng ngon.",
        "Dịch vụ hỗ trợ {p} tốt, {sub} cảm thấy được quan tâm.",
        "{sub} mua {p} làm quà tặng, ai cũng khen đẹp và chất.",
        "{p} nhỏ gọn, tiện dụng — đúng thứ {sub} cần tìm!",
        "Giá {p} hợp lý mà chất lượng tốt, {sub} rất vừa ý.",
        "{sub} dùng {p} thấy cuộc sống tiện hơn nhiều.",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "tích cực", "hạnh phúc", "electronics", 8)
        out += make(tpl, "tích cực", "hạnh phúc", "service", 5)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 3: RẤT TÍCH CỰC + NGẠC NHIÊN
# ─────────────────────────────────────────────────────────────────────────────
def gen_very_pos_surprise():
    tpls = [
        "{sub} thực sự không ngờ {p} lại tốt đến vậy, vượt mọi kỳ vọng!",
        "Wow {p} quá tuyệt, {sub} không nghĩ nó lại xuất sắc đến mức này!",
        "Bất ngờ hoàn toàn với chất lượng {p}, đỉnh hơn cả những gì {sub} mong đợi!",
        "{sub} cứ nghĩ {p} ở mức bình thường, ai ngờ xịn đến vậy, quá bất ngờ!",
        "Không thể tin được {p} lại hoàn hảo đến vậy, {sub} thực sự bất ngờ!",
        "{p} vượt xa mọi kỳ vọng của {sub}, không ngờ chất lượng lại đỉnh thế!",
        "{sub} shock theo nghĩa tích cực khi dùng {p}, quá hoàn hảo!",
        "Wow, {sub} không tưởng tượng được {p} lại tốt đến mức này!",
        "{p} làm {sub} bất ngờ hoàn toàn — chưa bao giờ thấy sản phẩm tốt thế!",
        "Phải thốt lên 'ồ' khi lần đầu dùng {p}, {sub} thực sự ngạc nhiên tích cực!",
        "{sub} đặt mua {p} không kỳ vọng nhiều nhưng hóa ra lại xuất sắc quá!",
        "Không dám tin vào mắt mình khi thấy chất lượng {p}, {sub} cực kỳ ấn tượng!",
        "{p} đã làm {sub} phải thốt lên kinh ngạc ngay lần đầu sử dụng!",
        "{sub} bất ngờ vì {p} còn tốt hơn cả review 5 sao!",
        "Thật khó tin nhưng {p} thực sự quá xuất sắc, {sub} không ngờ được!",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "rất tích cực", "ngạc nhiên", "electronics", 8)
        out += make(tpl, "rất tích cực", "ngạc nhiên", "service", 4)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 4: TÍCH CỰC + NGẠC NHIÊN
# ─────────────────────────────────────────────────────────────────────────────
def gen_pos_surprise():
    tpls = [
        "{p} không hề tệ như lời đồn, dùng rất ổn — {sub} bất ngờ!",
        "{sub} không nghĩ {p} lại tốt đến vậy với mức giá này.",
        "Hóa ra {p} dùng khá tốt, {sub} bất ngờ vì ban đầu còn nghi ngại.",
        "{p} tốt hơn {sub} nghĩ nhiều, cảm giác khá bất ngờ và hài lòng.",
        "{sub} đặt thử không kỳ vọng nhiều, nhưng {p} lại dùng được hẳn.",
        "Bất ngờ nhẹ khi {p} lại hoạt động tốt như vậy dù giá bình dân.",
        "{sub} cứ lo không dùng được nhưng {p} lại ổn hơn nhiều so với tưởng tượng.",
        "Thật ra {p} khá tốt, {sub} ban đầu hoài nghi nhưng giờ ưng lắm rồi.",
        "{p} gây bất ngờ tích cực cho {sub}, đáng tiền hơn tưởng.",
        "{sub} thấy {p} ổn hơn kỳ vọng, review tốt là có lý do.",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "tích cực", "ngạc nhiên", "electronics", 8)
        out += make(tpl, "tích cực", "ngạc nhiên", "service", 4)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 5: TIÊU CỰC + TỨC GIẬN
# ─────────────────────────────────────────────────────────────────────────────
def gen_neg_angry():
    tpls = [
        "{sub} vô cùng thất vọng và tức giận với {p}, tệ quá!",
        "{p} hỏng ngay sau 2 ngày, {sub} tức điên — tiền mất tật mang!",
        "Dịch vụ {p} quá tệ, {sub} không thể chấp nhận cách phục vụ như vậy!",
        "{sub} khiếu nại {p} mà không ai giải quyết, quá bức xúc!",
        "Mua {p} về chất lượng không như quảng cáo, {sub} cảm thấy bị lừa!",
        "{p} giao trễ cả tuần mà còn bị vỡ, {sub} không chịu được nữa!",
        "{sub} tức giận khi {p} không hoạt động đúng như mô tả!",
        "Chất lượng {p} quá tệ so với giá tiền, {sub} cảm thấy bị bóc lột!",
        "{p} hỏng ngay lần dùng đầu tiên, {sub} cực kỳ bực bội!",
        "{sub} đã mua nhiều lần nhưng lần này {p} làm {sub} thực sự thất vọng!",
        "Thái độ nhân viên {p} quá tệ, {sub} không bao giờ quay lại nữa!",
        "{sub} đã chờ đợi lâu để nhận {p} nhưng hàng lại bị lỗi, quá quá tệ!",
        "Phục vụ {p} thiếu chuyên nghiệp, {sub} cảm thấy bị coi thường!",
        "{sub} vừa tốn tiền vừa tốn công mà {p} vẫn không hoạt động được!",
        "{p} không xứng đáng với số tiền {sub} bỏ ra, tức ghê!",
        "Nhận {p} mà thiếu phụ kiện, {sub} phải chờ giao lại cả tuần — bực cực!",
        "{sub} đã liên hệ hỗ trợ {p} nhiều lần nhưng không ai phản hồi, tức thật!",
        "{p} kém chất lượng trầm trọng, {sub} cảm thấy bị lừa dối hoàn toàn!",
        "Màu sắc và chất liệu {p} khác xa ảnh, {sub} vừa bực vừa tiếc tiền!",
        "{sub} đổi trả {p} mà shop không hỗ trợ, thái độ hỗn hào — tức lắm!",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "tiêu cực", "tức giận", "electronics", 8)
        out += make(tpl, "tiêu cực", "tức giận", "service", 5)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 6: RẤT TIÊU CỰC + TỨC GIẬN
# ─────────────────────────────────────────────────────────────────────────────
def gen_very_neg_angry():
    tpls = [
        "{sub} căm phẫn với chất lượng {p}, tệ nhất từ trước đến nay!",
        "Không thể tha thứ được khi {p} lại tệ đến vậy, {sub} vô cùng tức giận!",
        "{p} là thứ tệ nhất {sub} từng mua, không bao giờ quay lại!",
        "{sub} đòi hoàn tiền ngay vì {p} quá tệ — không chấp nhận được!",
        "Chất lượng {p} thảm họa, {sub} bức xúc đến mức phải lên tiếng công khai!",
        "{sub} cực kỳ phẫn nộ vì {p} hỏng hoàn toàn chỉ sau 1 ngày!",
        "Đây là lần cuối cùng {sub} mua {p} — quá tệ, không thể chịu được!",
        "{p} gây thiệt hại cho {sub}, {sub} sẽ phải đưa lên cơ quan chức năng!",
        "{sub} không bao giờ tin tưởng {p} nữa sau sự cố này, kinh khủng thật!",
        "Trải nghiệm với {p} là ác mộng tệ nhất của {sub}, quá quá tệ!",
        "{p} không có lương tâm khi bán hàng kém chất lượng như vậy cho {sub}!",
        "Mua {p} là quyết định tệ nhất của {sub}, hối hận vô cùng!",
        "{sub} không còn từ nào để diễn tả sự phẫn nộ với {p}!",
        "{p} giao hàng sai, hỏng hóc, dịch vụ hậu mãi zero — {sub} tức điên!",
        "{sub} cảm thấy bị lừa đảo hoàn toàn khi mua {p} này!",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "rất tiêu cực", "tức giận", "electronics", 8)
        out += make(tpl, "rất tiêu cực", "tức giận", "service", 5)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 7: RẤT TIÊU CỰC + SỢ HÃI
# ─────────────────────────────────────────────────────────────────────────────
def gen_very_neg_fear():
    tpls = [
        "Dùng {p} thấy nóng ran bất thường, {sub} thực sự rất sợ bị cháy nổ!",
        "{p} phát ra tiếng kêu lạ và bốc mùi khét, {sub} hoảng hốt không dám dùng nữa!",
        "{sub} rất lo sợ {p} bị rò điện gây nguy hiểm cho gia đình, quá tệ!",
        "Mỗi lần cắm {p} là thấy chập chờn tia lửa, {sub} sợ phát khiếp!",
        "Chất lượng {p} quá đáng sợ, dùng mà nơm nớp lo hỏng hóc gây tai nạn!",
        "{p} bốc khói và nóng bất thường, {sub} vội rút phích cắm vì sợ cháy!",
        "{sub} không dám dùng {p} nữa vì nguy cơ gây hại sức khỏe quá rõ ràng!",
        "{p} bị nứt vỡ và gây điện giật nhẹ, {sub} sợ hãi không dám chạm vào!",
        "{sub} hoảng loạn khi {p} đột ngột bốc khói giữa đêm, quá nguy hiểm!",
        "{p} gây dị ứng da nặng cho {sub}, sợ không dám dùng tiếp nữa!",
        "Pin {p} phồng lên bất thường, {sub} sợ nổ nên phải vứt ngay lập tức!",
        "{sub} vô cùng hoảng sợ khi {p} phát nổ nhỏ trong lúc đang sạc!",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "rất tiêu cực", "sợ hãi", "electronics", 18)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 8: TIÊU CỰC + BUỒN BÃ
# ─────────────────────────────────────────────────────────────────────────────
def gen_neg_sad():
    tpls = [
        "{sub} thất vọng và buồn khi {p} không như kỳ vọng.",
        "Mua {p} với nhiều kỳ vọng nhưng cuối cùng {sub} thất vọng vô cùng.",
        "{sub} buồn lắm khi {p} hỏng chỉ sau vài ngày dùng.",
        "{p} không xứng đáng, {sub} tiếc tiền và cảm thấy buồn.",
        "{sub} cảm thấy thất vọng sâu sắc với chất lượng {p}.",
        "Trông đợi {p} nhiều nhưng khi nhận được lại quá tệ, {sub} buồn lắm.",
        "{sub} cảm thấy hụt hẫng khi {p} không hoạt động như quảng cáo.",
        "{p} gây thất vọng cho {sub}, tiếc nuối mãi chẳng thể thôi.",
        "Nhìn {p} bị lỗi mà {sub} buồn không nói nên lời.",
        "{sub} vừa nhận {p} đã thấy ngay chất lượng kém, buồn và thất vọng.",
        "Màu sắc {p} khác ảnh nhiều lắm, {sub} hụt hẫng và buồn.",
        "{sub} không muốn dùng {p} nữa, buồn vì đã lãng phí tiền.",
        "{p} là nỗi thất vọng lớn của {sub} trong lần mua sắm này.",
        "{sub} cảm thấy chán nản với chất lượng {p}, không muốn mua nữa.",
        "Hàng {p} kém hơn nhiều so với ảnh, {sub} không khỏi buồn lòng.",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "tiêu cực", "buồn bã", "electronics", 8)
        out += make(tpl, "tiêu cực", "buồn bã", "service", 5)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 9: RẤT TIÊU CỰC + BUỒN BÃ
# ─────────────────────────────────────────────────────────────────────────────
def gen_very_neg_sad():
    tpls = [
        "{sub} vô cùng buồn và thất vọng với {p}, tệ nhất từ trước đến nay.",
        "{p} phá vỡ kỳ vọng hoàn toàn của {sub}, nỗi buồn không thể diễn tả.",
        "{sub} tiếc lắm khi mua {p}, tiền mất mà thứ nhận được lại quá kém.",
        "{p} là thứ gây ra nhiều buồn phiền nhất cho {sub} trong thời gian qua.",
        "{sub} không ngờ {p} lại tệ đến vậy, lòng thất vọng khôn nguôi.",
        "Chất lượng {p} quá thảm, {sub} không khỏi đau lòng vì đã tin tưởng.",
        "{p} đã làm {sub} phải trải qua những ngày thực sự buồn bã và thất vọng.",
        "{sub} cảm thấy mình bị lừa hoàn toàn bởi {p}, đau lòng lắm.",
        "Mua {p} với niềm tin mà chỉ nhận lại sự thất vọng tột cùng, {sub} buồn vô cùng.",
        "Trải nghiệm với {p} quá tồi tệ, {sub} cảm thấy chán nản và mệt mỏi.",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "rất tiêu cực", "buồn bã", "electronics", 11)
        out += make(tpl, "rất tiêu cực", "buồn bã", "service", 6)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 10: TIÊU CỰC + NGẠC NHIÊN (CẢI TIẾN 3 — nhãn còn thiếu)
# ─────────────────────────────────────────────────────────────────────────────
def gen_neg_surprise():
    tpls = [
        "{sub} thực sự bất ngờ vì {p} lại tệ đến vậy, thất vọng quá!",
        "Không ngờ {p} lại có chất lượng kém như thế này, {sub} không hài lòng.",
        "Ủa sao {p} lại bị lỗi ngay từ đầu vậy? {sub} thất vọng thật sự.",
        "{sub} không nghĩ {p} lại dở đến vậy, cần cải thiện nhiều.",
        "Giao hàng trễ mà {p} còn bị xước, {sub} bất ngờ vì dịch vụ tệ thế.",
        "Sao {p} này lại bị lỗi màn hình ngay từ hộp? Chưa từng thấy thế bao giờ.",
        "Thật khó tin khi {p} có giá cao như vậy mà chất lượng lại tệ vậy.",
        "{sub} cứ nghĩ {p} sẽ tốt hơn thế, nhưng thực tế lại làm {sub} thất vọng.",
        "{sub} ngạc nhiên theo hướng tiêu cực khi {p} lại tệ đến mức này.",
        "Ai mà nghĩ {p} lại có chất lượng như vậy, {sub} không thể ngờ được!",
        "{p} giao trễ hơn dự kiến cả tuần lễ, {sub} bất ngờ và thất vọng.",
        "Hóa ra {p} lại tệ thế, {sub} thực sự không ngờ khi nhận hàng.",
        "{sub} không thể tin nổi {p} lại sai size hoàn toàn so với mô tả!",
        "Ủa sao {p} mới dùng được 3 ngày đã hỏng? {sub} quá bất ngờ và thất vọng.",
        "{p} đến tay {sub} trong tình trạng bị móp méo — thật không thể tin được!",
        "{sub} chưa bao giờ gặp {p} tệ đến vậy, bất ngờ theo chiều hướng xấu.",
        "Không hiểu sao {p} bán chạy vậy mà dùng lại dở thế, {sub} lắc đầu.",
        "{sub} đặt mua {p} vì review tốt nhưng thực tế lại trái ngược hoàn toàn!",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "tiêu cực", "ngạc nhiên", "electronics", 6)
        out += make(tpl, "tiêu cực", "ngạc nhiên", "service", 4)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 11: TRUNG TÍNH + NGẠC NHIÊN
# ─────────────────────────────────────────────────────────────────────────────
def gen_neu_surprise():
    tpls = [
        "{p} bình thường, không có gì đặc biệt.",
        "Chất lượng {p} ở mức bình thường, dùng tạm ổn.",
        "{p} dùng bình thường, đúng với tầm giá.",
        "Không quá tốt cũng không quá tệ, {p} tạm được.",
        "Đóng gói {p} bình thường, giao hàng đúng hẹn.",
        "{sub} cảm nhận về {p} khá bình thường, không nổi bật.",
        "{p} không có điểm gì chê nhưng cũng không quá xuất sắc.",
        "Dùng {p} tạm ổn cho nhu cầu cơ bản hàng ngày.",
        "{p} không phải không tốt, chỉ là giá hơi đắt.",
        "Chất lượng {p} ổn nhưng mức giá hơi cao một chút.",
        "{p} giao hơi chậm một chút nhưng hàng dùng tạm ổn.",
        "Không đến mức tệ, {p} dùng được nhưng hơi nóng.",
        "Thiết kế {p} chưa đẹp lắm nhưng bù lại dùng khá bền.",
        "{p} có vài điểm chưa ổn nhưng nhìn chung {sub} vẫn chấp nhận được.",
        "{sub} mua {p} dùng thử, cảm giác bình thường không ấn tượng.",
        "{p} không ổn định lắm nhưng cũng không quá tệ để phàn nàn.",
        "{sub} không kỳ vọng nhiều vào {p} và thực tế cũng đúng như vậy.",
        "Trải nghiệm với {p} ở mức trung bình, chẳng có gì nổi bật.",
        "{p} đáp ứng được nhu cầu tối thiểu, không hơn không kém.",
        "{sub} chưa quyết định mua lại {p} vì thấy không có gì đặc biệt.",
        "Nhìn chung {p} ổn, nhưng {sub} nghĩ có thể tìm được lựa chọn tốt hơn.",
        "{p} không tệ nhưng cũng không để lại ấn tượng gì với {sub}.",
        "{sub} dùng {p} được vài hôm, cảm giác bình thường, không có gì đáng khen hay chê.",
        "Hàng {p} giống mô tả, không hơn không kém — {sub} thấy ổn.",
        "{p} giao đúng ngày, chất lượng bình thường, {sub} không phàn nàn.",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "trung tính", "ngạc nhiên", "electronics", 8)
        out += make(tpl, "trung tính", "ngạc nhiên", "service", 3)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 12: TRUNG TÍNH + HẠNH PHÚC (CẢI TIẾN 3 — nhãn còn thiếu)
# ─────────────────────────────────────────────────────────────────────────────
def gen_neu_happy():
    tpls = [
        "{sub} đã nhận được {p}, mọi thứ đầy đủ và đúng như mô tả cơ bản.",
        "{p} đến đúng hẹn, không thiếu gì, {sub} cảm thấy nhẹ nhõm.",
        "Nhận được {p} rồi, hàng bình thường nhưng {sub} hài lòng vì đủ đồ.",
        "{p} giao đúng ngày, {sub} vui vì không phải chờ lâu.",
        "Mọi thứ với {p} đều ổn, {sub} không phàn nàn gì, cảm thấy ổn áp.",
        "{sub} vui vì {p} hoạt động đúng như mong đợi, không hơn không kém.",
        "Đặt {p} về dùng thử thấy bình thường, nhưng {sub} cảm thấy hài lòng vừa đủ.",
        "{sub} ổn với {p}, không có gì đặc sắc nhưng cũng không cần phàn nàn.",
        "{p} không có gì nổi bật nhưng {sub} thấy thoải mái khi sử dụng.",
        "{sub} nhẹ nhõm khi {p} hoạt động bình thường sau khi lo lắng vô ích.",
        "{p} đơn giản và ổn thỏa, {sub} hài lòng ở mức chấp nhận được.",
        "Dùng {p} thấy OK, {sub} không cần đòi hỏi gì thêm.",
        "{sub} thoải mái với {p}, đủ dùng là được, không cần phải xuất sắc.",
        "{p} đáp ứng đủ nhu cầu của {sub}, vui vì đơn giản mà hiệu quả.",
        "{sub} hài lòng vừa đủ với {p} — dùng bình thường, không có vấn đề gì.",
        "Nhận {p} thấy nguyên vẹn, {sub} vui vì lo giao hàng bị bể mà không xảy ra.",
        "{p} hoạt động ổn định, {sub} cảm thấy nhẹ nhõm và hài lòng bình thường.",
        "{sub} dùng {p} mỗi ngày và cảm thấy ổn, không có gì để than thở.",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "trung tính", "hạnh phúc", "electronics", 6)
        out += make(tpl, "trung tính", "hạnh phúc", "service", 4)
        out += make(tpl, "trung tính", "hạnh phúc", "life", 2)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 13: TRUNG TÍNH + SỢ HÃI
# ─────────────────────────────────────────────────────────────────────────────
def gen_neu_fear():
    tpls = [
        "Hơi lo lắng không biết {p} dùng lâu có bền không, hiện tại thấy bình thường.",
        "{sub} còn hơi e ngại về xuất xứ của {p}, nhưng dùng thử thì thấy tạm ổn.",
        "Ban đầu {sub} hơi sợ {p} không tương thích với máy, may mà vẫn hoạt động bình thường.",
        "Thấy {p} hơi mỏng manh nên {sub} dùng cũng hơi lo, nhưng chưa thấy lỗi gì.",
        "{sub} hơi hồi hộp khi đặt {p} online, nhận hàng thấy ở mức bình thường.",
        "{sub} lo ngại về độ bền của {p} nhưng tạm thời chưa có vấn đề gì.",
        "Dùng {p} mà {sub} cứ thấy hồi hộp không biết có bị lỗi không, nhưng đến nay vẫn ổn.",
        "{sub} lo {p} không hoạt động được, nhưng cuối cùng vẫn dùng bình thường.",
        "Hơi nghi ngờ về chất lượng {p} lúc đầu, nhưng dùng thử thấy không có vấn đề.",
        "{sub} thấy hơi lo khi đọc review về {p}, nhưng thực tế dùng thấy ổn hơn.",
        "{p} có vẻ bình thường nhưng {sub} vẫn lo không biết có hỏng sớm không.",
        "{sub} e dè khi sử dụng {p} lần đầu vì sợ bị lỗi, may là ổn.",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "trung tính", "sợ hãi", "electronics", 16)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 14: TÍCH CỰC + SỢ HÃI (CẢI TIẾN 3 — nhãn còn thiếu)
# ─────────────────────────────────────────────────────────────────────────────
def gen_pos_fear():
    tpls = [
        "{p} dùng khá tốt, nhưng {sub} hơi lo không biết dùng lâu có an toàn không.",
        "{sub} thích {p} lắm, chỉ hơi lo không biết pin có phát nổ không.",
        "Chất lượng {p} ổn, nhưng {sub} lo ngại về xuất xứ không rõ ràng.",
        "{p} hoạt động tốt, nhưng {sub} lo không biết bảo hành có đúng hạn không.",
        "{sub} hài lòng với {p} nhưng vẫn thấy hơi hồi hộp không biết có lỗi sau không.",
        "Dùng {p} thấy OK, nhưng {sub} lo ngại về tính ổn định lâu dài.",
        "{p} tốt đấy nhưng {sub} lo không biết an toàn khi dùng lâu dài không.",
        "{sub} ưng {p} nhưng vẫn hơi lo vì chưa có review dài hạn nào.",
        "{p} hoạt động tốt hơn kỳ vọng, nhưng {sub} lo ngại về độ an toàn khi sạc ban đêm.",
        "{sub} thấy {p} ổn, chỉ lo một chút về thương hiệu chưa rõ ràng.",
        "{p} dùng được và {sub} hài lòng, nhưng lo ngại nhẹ về nhiệt độ máy.",
        "{sub} thích {p}, chỉ hơi lo vì mua hàng lần đầu tại shop này.",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "tích cực", "sợ hãi", "electronics", 15)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 15: TÍCH CỰC + BUỒN BÃ (trải nghiệm tốt nhưng buồn vì kết thúc)
# ─────────────────────────────────────────────────────────────────────────────
def gen_pos_sad():
    tpls = [
        "{sub} rất thích {p} nhưng tiếc nuối vì giờ nó đã hỏng rồi.",
        "{p} dùng rất tốt, nhưng {sub} buồn vì hết hàng không mua thêm được.",
        "{sub} ưng {p} lắm, chỉ buồn vì mua trễ, nhiều màu đã hết.",
        "{p} chất lượng tốt, {sub} hài lòng nhưng buồn khi biết giá sắp tăng.",
        "{sub} thích {p} từ lâu, giờ mua được rồi nhưng lại buồn vì hết khuyến mãi.",
        "{p} tốt thật, {sub} tiếc vì không mua sớm hơn khi còn giảm giá.",
        "{sub} dùng {p} rất thích nhưng buồn vì sắp hết hàng và không còn sản xuất nữa.",
        "Chất lượng {p} đáng khen, {sub} hài lòng nhưng buồn vì mua bị thiếu phụ kiện.",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "tích cực", "buồn bã", "electronics", 10)
        out += make(tpl, "tích cực", "buồn bã", "service", 4)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 16: PHỦ ĐỊNH — Tích cực/Hạnh phúc (L1)
# ─────────────────────────────────────────────────────────────────────────────
def gen_negation_pos():
    tpls = [
        "{sub} không thất vọng chút nào về {p} này!",
        "Mua {p} về dùng {sub} không hề thất vọng tí nào.",
        "Dùng {p} rồi mới thấy không thất vọng chút nào cả!",
        "Chất lượng {p} không tệ chút nào, {sub} khá hài lòng.",
        "{sub} chẳng hề thất vọng khi chọn mua {p} này.",
        "{sub} không hối hận chút nào khi mua {p}, rất đáng tiền.",
        "Chẳng có gì để chê ở {p} này cả, {sub} quá ưng.",
        "{sub} không thấy bất kỳ nhược điểm nào ở {p} sau khi dùng thử.",
        "{p} không hề làm {sub} thất vọng, dùng ngon hơn kỳ vọng.",
        "{sub} không phàn nàn được gì về {p}, mọi thứ đều ổn.",
        "Không có gì đáng chê ở {p}, {sub} hoàn toàn hài lòng.",
        "{sub} không nghĩ mình có thể không hài lòng với {p} này.",
        "{p} không tệ chút nào, {sub} cảm thấy đây là quyết định đúng đắn.",
        "Chẳng có lý do gì để {sub} không thích {p} này cả!",
        "{sub} không lo lắng gì về {p} vì nó hoạt động hoàn toàn ổn định.",
    ]
    out = []
    for tpl in tpls:
        out += make(tpl, "tích cực", "hạnh phúc", "electronics", 8)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 17: MIỀN DỊCH VỤ — đa sắc thái
# ─────────────────────────────────────────────────────────────────────────────
def gen_service_domain():
    tpls_map = [
        # (template, sentiment, emotion, domain)
        ("{sub} rất hài lòng với dịch vụ tại {p}, nhân viên thân thiện và nhiệt tình!", "rất tích cực", "hạnh phúc"),
        ("{p} phục vụ cực kỳ tốt, {sub} sẽ quay lại lần sau chắc chắn!", "rất tích cực", "hạnh phúc"),
        ("Trải nghiệm tại {p} thật tuyệt vời, {sub} không thể hài lòng hơn!", "rất tích cực", "hạnh phúc"),
        ("{sub} hài lòng với {p}, dịch vụ tốt và giá cả hợp lý.", "tích cực", "hạnh phúc"),
        ("{p} phục vụ ổn, {sub} thấy xứng đáng với số tiền bỏ ra.", "tích cực", "hạnh phúc"),
        ("{sub} vô cùng thất vọng với {p}, phục vụ tệ và thái độ nhân viên kém!", "tiêu cực", "tức giận"),
        ("Chờ cả tiếng đồng hồ mà {p} vẫn không phục vụ, {sub} tức điên!", "tiêu cực", "tức giận"),
        ("{p} bình thường, không có gì đặc biệt, {sub} có thể thử chỗ khác.", "trung tính", "ngạc nhiên"),
        ("Dịch vụ tại {p} ở mức chấp nhận được, không tệ nhưng cũng không xuất sắc.", "trung tính", "ngạc nhiên"),
        ("{sub} không ngờ {p} lại tệ đến vậy, nhân viên thiếu chuyên nghiệp hoàn toàn!", "tiêu cực", "ngạc nhiên"),
        ("{p} nhanh, gọn, chất lượng — {sub} sẽ recommend cho bạn bè ngay!", "rất tích cực", "hạnh phúc"),
        ("{sub} thất vọng với {p} vì đặt hàng xong bị huỷ mà không báo trước.", "tiêu cực", "buồn bã"),
        ("{p} phục vụ chuyên nghiệp, {sub} cảm thấy được tôn trọng và quan tâm.", "tích cực", "hạnh phúc"),
        ("{sub} bất ngờ vì {p} phục vụ nhanh hơn kỳ vọng rất nhiều!", "tích cực", "ngạc nhiên"),
        ("{p} quá đông, chờ lâu, {sub} nản lòng và không muốn quay lại.", "tiêu cực", "buồn bã"),
    ]
    out = []
    for tpl, sent, emo in tpls_map:
        out += make(tpl, sent, emo, "service", 12)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# NHÓM 18: MIỀN ĐỜI SỐNG — trung tính out-of-domain
# ─────────────────────────────────────────────────────────────────────────────
def gen_life_domain():
    tpls_map = [
        ("{sub} vừa xong {p}, mọi thứ diễn ra bình thường.", "trung tính", "ngạc nhiên"),
        ("{sub} đang xem {p}, nội dung bình thường không có gì nổi bật.", "trung tính", "ngạc nhiên"),
        ("Hôm nay {sub} tham gia {p}, không có gì đặc biệt xảy ra.", "trung tính", "ngạc nhiên"),
        ("{p} kết thúc rồi, mọi thứ bình thường như mọi lần.", "trung tính", "ngạc nhiên"),
        ("{sub} có một {p} thật sự tuyệt vời, cảm thấy hạnh phúc lắm!", "tích cực", "hạnh phúc"),
        ("{p} vừa rồi rất vui, {sub} cảm thấy được nạp đầy năng lượng.", "tích cực", "hạnh phúc"),
        ("{p} thật tệ, {sub} cảm thấy mất hứng hoàn toàn.", "tiêu cực", "buồn bã"),
        ("{sub} thất vọng vì {p} không như kỳ vọng, buồn lắm.", "tiêu cực", "buồn bã"),
        ("{p} quá tuyệt, {sub} không thể quên được khoảnh khắc đó!", "rất tích cực", "hạnh phúc"),
        ("{sub} không muốn {p} kết thúc, cảm giác tiếc nuối nhưng vui.", "tích cực", "buồn bã"),
        ("{p} căng thẳng lắm, {sub} lo lắng không biết kết quả ra sao.", "trung tính", "sợ hãi"),
        ("{sub} cảm thấy hồi hộp trước {p}, không biết có qua được không.", "trung tính", "sợ hãi"),
        ("{sub} vui mừng khi {p} kết thúc tốt đẹp hơn mong đợi.", "tích cực", "hạnh phúc"),
        ("{p} kéo dài và nhàm chán, {sub} cảm thấy mệt mỏi.", "tiêu cực", "buồn bã"),
        ("{sub} ấn tượng với {p}, mọi thứ được tổ chức rất chuyên nghiệp.", "tích cực", "ngạc nhiên"),
        ("{p} quá hay, {sub} không ngờ nội dung lại thú vị và sâu sắc đến vậy!", "rất tích cực", "ngạc nhiên"),
        ("{sub} cảm thấy {p} ổn áp, không phàn nàn gì, hài lòng bình thường.", "trung tính", "hạnh phúc"),
    ]
    out = []
    for tpl, sent, emo in tpls_map:
        out += make(tpl, sent, emo, "life", 10)
    return out

# ─────────────────────────────────────────────────────────────────────────────
# BUILD DATASET CHÍNH
# ─────────────────────────────────────────────────────────────────────────────
TARGET = 5000

def build_dataset():
    random.seed(42)
    print("=" * 70)
    print(f"BERT DATA BUILDER v2.1 — MỤC TIÊU {TARGET} MẪU UNIQUE")
    print("=" * 70)

    # Load dữ liệu gốc
    with open(ORIGINAL_JSON, 'r', encoding='utf-8') as f:
        data = json.load(f)

    all_sentences, all_sentiments, all_emotions = [], [], []

    for item in data:
        sentence = item['text']
        sentiment_label = item['sentiment']
        emotion_label = item['emotion']
        if sentiment_label in SENTIMENT_MAP and emotion_label in EMOTION_MAP:
            all_sentences.append(sentence)
            all_sentiments.append(sentiment_label)
            all_emotions.append(emotion_label)

    print(f"\n[1/5] Dữ liệu gốc: {len(all_sentences)} mẫu")

    # ── CẢI TIẾN 1: Deduplication ────────────────────────────────────────
    seen_texts = set()
    dedup_s, dedup_sent, dedup_emo = [], [], []
    for s, sent, emo in zip(all_sentences, all_sentiments, all_emotions):
        key = s.strip().lower()
        if key not in seen_texts:
            seen_texts.add(key)
            dedup_s.append(s); dedup_sent.append(sent); dedup_emo.append(emo)
    removed = len(all_sentences) - len(dedup_s)
    print(f"[CẢI TIẾN 1] Deduplication: loại bỏ {removed} → còn {len(dedup_s)} unique")

    n_orig = len(dedup_s)
    all_sentences, all_sentiments, all_emotions = list(dedup_s), list(dedup_sent), list(dedup_emo)

    def add_samples(samples, label):
        added = 0
        for s, sent, emo in samples:
            key = s.strip().lower()
            if key not in seen_texts:
                seen_texts.add(key)
                all_sentences.append(s); all_sentiments.append(sent); all_emotions.append(emo)
                added += 1
        return added

    # ── CẢI TIẾN 2 + 3 + 4: Sinh mẫu từ tất cả nhóm ─────────────────────
    generators = [
        ("Rất tích cực + Hạnh phúc",   gen_very_pos_happy),
        ("Tích cực + Hạnh phúc",        gen_pos_happy),
        ("Rất tích cực + Ngạc nhiên",   gen_very_pos_surprise),
        ("Tích cực + Ngạc nhiên",       gen_pos_surprise),
        ("Tiêu cực + Tức giận",         gen_neg_angry),
        ("Rất tiêu cực + Tức giận",     gen_very_neg_angry),
        ("Rất tiêu cực + Sợ hãi",       gen_very_neg_fear),
        ("Tiêu cực + Buồn bã",          gen_neg_sad),
        ("Rất tiêu cực + Buồn bã",      gen_very_neg_sad),
        ("Tiêu cực + Ngạc nhiên [MỚI]", gen_neg_surprise),
        ("Trung tính + Ngạc nhiên",     gen_neu_surprise),
        ("Trung tính + Hạnh phúc [MỚI]",gen_neu_happy),
        ("Trung tính + Sợ hãi",         gen_neu_fear),
        ("Tích cực + Sợ hãi [MỚI]",    gen_pos_fear),
        ("Tích cực + Buồn bã",          gen_pos_sad),
        ("Phủ định → Tích cực",         gen_negation_pos),
        ("Miền dịch vụ",                gen_service_domain),
        ("Miền đời sống",               gen_life_domain),
    ]

    total_added = 0
    for label, gen_fn in generators:
        samples = gen_fn()
        n = add_samples(samples, label)
        total_added += n
        print(f"  + {label:35s}: +{n:4d} → tổng {len(all_sentences)}")

    print(f"\n[CẢI TIẾN 2-4] Tổng cộng thêm {total_added} mẫu tổng hợp")

    # Cắt bớt mẫu tổng hợp dư thừa theo hướng cân bằng nhãn để đạt đúng TARGET = 5000
    current = len(all_sentences)
    if current > TARGET:
        excess = current - TARGET
        sent_counts = Counter(all_sentiments)
        emo_counts = Counter(all_emotions)
        synth_indices = list(range(n_orig, current))
        random.shuffle(synth_indices)

        drop_set = set()
        for _ in range(excess):
            best_idx = max(
                synth_indices,
                key=lambda i: (
                    -1 if i in drop_set else 1,
                    sent_counts[all_sentiments[i]] + emo_counts[all_emotions[i]],
                    emo_counts[all_emotions[i]],
                    sent_counts[all_sentiments[i]],
                ),
            )
            drop_set.add(best_idx)
            sent_counts[all_sentiments[best_idx]] -= 1
            emo_counts[all_emotions[best_idx]] -= 1

        keep_indices = [i for i in range(current) if i not in drop_set]
        all_sentences = [all_sentences[i] for i in keep_indices]
        all_sentiments = [all_sentiments[i] for i in keep_indices]
        all_emotions = [all_emotions[i] for i in keep_indices]
        total_added = len(all_sentences) - n_orig
        print(f"⚖️  Đã cân bằng và cắt gọn {excess} mẫu tổng hợp dư → đúng {len(all_sentences)} mẫu (giữ nguyên {n_orig} mẫu gốc)")
    elif len(all_sentences) < TARGET:
        print(f"⚠️  Hiện có {len(all_sentences)} mẫu — chưa đủ {TARGET}. Có thể tăng multiplier.")
    else:
        print(f"✅ Đạt đúng {len(all_sentences)} mẫu (mục tiêu: {TARGET})")

    # ── CẢI TIẾN 5: Tokenize bằng pyvi ───────────────────────────────────
    if USE_PYVI:
        print(f"\n[CẢI TIẾN 5] Đang tokenize {len(all_sentences)} câu bằng pyvi ViTokenizer...")
        tokenized = []
        for i, s in enumerate(all_sentences):
            tokenized.append(vi_tokenize(s))
            if (i + 1) % 1000 == 0:
                print(f"  ... đã xử lý {i + 1}/{len(all_sentences)}")
        all_sentences = tokenized
        print(f"[CẢI TIẾN 5] Tokenize hoàn tất.")
    else:
        print("[CẢI TIẾN 5] Bỏ qua tokenize (pyvi không có).")

    # ── Thống kê phân phối ────────────────────────────────────────────────
    sent_dist = Counter(all_sentiments)
    emo_dist  = Counter(all_emotions)
    print(f"\n📊 Phân phối Sentiment:")
    for k, v in sorted(sent_dist.items(), key=lambda x: -x[1]):
        bar = "█" * (v // 30)
        print(f"   {k:15s}: {v:5d}  {bar}")
    print(f"\n📊 Phân phối Emotion:")
    for k, v in sorted(emo_dist.items(), key=lambda x: -x[1]):
        bar = "█" * (v // 30)
        print(f"   {k:12s}: {v:5d}  {bar}")

    # ── Lưu kết quả ──────────────────────────────────────────────────────
    output_data = {
        "metadata": {
            "total": len(all_sentences),
            "unique_original": len(dedup_s),
            "added_synthetic": total_added,
            "pyvi_tokenized": USE_PYVI,
            "version": "2.1",
        },
        "data": [
            {"sentence": s, "sentiment": sent, "emotion": emo}
            for s, sent, emo in zip(all_sentences, all_sentiments, all_emotions)
        ]
    }

    with open(BERT_DATA_JSON, 'w', encoding='utf-8') as f:
        json.dump(output_data, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 70)
    print(f"✅ Đã lưu {len(all_sentences)} mẫu vào {BERT_DATA_JSON}")
    print("=" * 70)


if __name__ == '__main__':
    build_dataset()
