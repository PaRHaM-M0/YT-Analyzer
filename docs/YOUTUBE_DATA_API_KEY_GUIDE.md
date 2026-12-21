# راهنمای کامل نسخهٔ YouTube Data API

این راهنما برای برنامهٔ دسکتاپ **YouTube Channel Analyzer — Data API Edition** است؛ برنامه‌ای جدا از نسخهٔ yt-dlp.

## این نسخه چه می‌کند؟

- فایل Markdown فهرست کانال‌ها را می‌خواند.
- از **YouTube Data API v3 رسمی** برای پیدا کردن uploads playlist و خواندن حداکثر ۱۰۰ ویدیوی اخیر هر کانال استفاده می‌کند.
- تاریخ انتشار را از `snippet.publishedAt` می‌گیرد و در گزارش به‌صورت روز UTC ثبت می‌کند.
- فایل ویدیو/صوت را دانلود نمی‌کند.
- از yt-dlp، کوکی مرورگر یا ورود به حساب YouTube استفاده نمی‌کند.
- دو گزارش `channel_summaries.md` و `all_videos.md` می‌سازد.

`publishedAt` زمان انتشار عمومی ثبت‌شده در YouTube است؛ اگر ویدیویی ابتدا خصوصی بوده یا زمان انتشار زمان‌بندی‌شده داشته، این مقدار لزوماً زمان اولیهٔ بارگذاری فایل نیست. مستند رسمی میدان `publishedAt` را ISO 8601 معرفی می‌کند: <https://developers.google.com/youtube/v3/docs/videos>

---

## بخش ۱: ساخت پروژه و گرفتن API key

### ۱. وارد Google Cloud Console شو

این صفحه را باز کن:

<https://console.cloud.google.com/>

برای مدیریت پروژه باید با حساب گوگل وارد شوی. **این کار به معنی ورود برنامه به YouTube نیست.** برنامه از OAuth یا کوکی حساب تو استفاده نمی‌کند؛ API key فقط درخواست‌های دادهٔ عمومی را به پروژهٔ Cloud نسبت می‌دهد.

### ۲. یک پروژه بساز

1. بالای صفحه روی فهرست انتخاب پروژه کلیک کن.
2. **New project** را انتخاب کن.
3. یک نام مثل `YT Channel Reports` وارد کن.
4. اگر سازمان/Location خواسته شد، برای استفادهٔ شخصی معمولاً می‌توانی مقدار پیش‌فرض را نگه داری.
5. روی **Create** بزن و مطمئن شو پروژهٔ تازه ساخته‌شده انتخاب شده است.

اگر از قبل پروژه‌ای داری، می‌توانی همان را انتخاب کنی.

### ۳. YouTube Data API v3 را فعال کن

1. صفحهٔ کتابخانهٔ API را باز کن: <https://console.cloud.google.com/apis/library/youtube.googleapis.com>
2. اگر لازم شد، پروژهٔ درست را از بالای صفحه انتخاب کن.
3. روی **Enable** بزن.
4. صبر کن تا فعال‌سازی کامل شود.

بدون این مرحله ممکن است برنامه خطای `API_NOT_ENABLED` بدهد.

### ۴. API key بساز

1. برو به **APIs & Services → Credentials** یا این صفحه را باز کن: <https://console.cloud.google.com/apis/credentials>
2. روی **Create credentials → API key** کلیک کن.
3. Google یک رشتهٔ بلند می‌سازد؛ این همان API key است.
4. کلید را کپی کن. آن را در فایل Markdown کانال‌ها، README، اسکرین‌شات، پیام عمومی یا GitHub قرار نده.

برای خواندن اطلاعات عمومی از API key استفاده می‌شود؛ OAuth و رمز جیمیل لازم نیست. راهنمای رسمی شروع کار: <https://developers.google.com/youtube/v3/getting-started>

### ۵. کلید را محدود کن

در پنجرهٔ کلید یا با کلیک روی کلید ساخته‌شده:

1. زیر **API restrictions** گزینهٔ **Restrict key** را انتخاب کن.
2. فقط **YouTube Data API v3** را انتخاب کن.
3. ذخیره کن.

این برنامهٔ دسکتاپ روی رایانهٔ خودت اجرا می‌شود و مانند یک وب‌سایت عمومی، HTTP referrer ثابت ندارد. برای استفادهٔ شخصی، محدودکردن کلید به خود API مهم است؛ محدودیت IP را فقط وقتی انتخاب کن که IP خروجی ثابت و قابل‌اعتماد داری، وگرنه ممکن است کلیدت کار نکند. کلید را فقط در برنامهٔ مورداعتمادت وارد کن.

اگر کلید به‌صورت عمومی افشا شد، در Credentials آن را حذف/غیرفعال کن و کلید تازه بساز.

---

## بخش ۲: اجرای برنامه

1. در پوشهٔ برنامه، `run_api.bat` را اجرا کن.
2. اگر PySide6 روی Python انتخاب‌شده نصب نباشد، launcher تلاش می‌کند `PySide6-Essentials` را نصب کند؛ برای این مرحله اینترنت لازم است.
3. API key را در کادر **API key** بچسبان. کادر به‌صورت پیش‌فرض مخفی است؛ **Show** فقط برای بررسی موقت است.
4. فایل Markdown کانال‌ها را با **Choose .md…** انتخاب کن.
5. **Review channels…** را بزن تا جدول شش‌ستونه باز شود. همهٔ کانال‌ها ابتدا انتخاب شده‌اند؛ موردها را تکی تغییر بده یا **Select all / Deselect all** را بزن و سپس **Apply selection** را انتخاب کن.
6. پوشهٔ گزارش‌ها را انتخاب کن.
7. **Start API scan** را بزن. فقط کانال‌های انتخاب‌شده بررسی می‌شوند.

کلید در برنامه ذخیره نمی‌شود؛ فقط تا پایان همان اجرا در حافظه می‌ماند و در پایان پاک می‌شود. کلید در log یا فایل گزارش نوشته نمی‌شود. اگر قرار است خروجی‌ها را برای کسی بفرستی، کلید را همراه آن‌ها نفرست.

### قالب فایل Markdown

این قالب‌ها پذیرفته می‌شوند:

```markdown
## Education

1. **Example Channel** - https://www.youtube.com/@ExampleHandle
   Interest Rate : High
   Purpose : Education

- [Another Channel](https://www.youtube.com/channel/UCxxxxxxxxxxxxxxxxxxxxxx)

- https://www.youtube.com/user/LegacyUsername
```

بهترین شناسه‌ها برای حل دقیق کانال، لینک `@handle` یا `/channel/UC…` هستند. لینک‌های قدیمی `/c/...` برای پیدا کردن کانال به `search.list` نیاز دارند، سهمیهٔ بیشتری مصرف می‌کنند و اگر نتیجه با نام داخل Markdown دقیقاً تطبیق نکند، برنامه برای جلوگیری از انتخاب کانال اشتباه متوقف می‌شود. اگر ممکن است، آن‌ها را با handle یا channel ID جایگزین کن.

### فایل‌های خروجی

برنامه دو فایل می‌نویسد:

- `channel_summaries.md` — وضعیت کانال‌ها، تعداد ویدیوها و فاصلهٔ میان تاریخ‌های انتشار موجود.
- `all_videos.md` — عنوان، لینک، تاریخ انتشار UTC و مدت هر ویدیوی برگشتی.

اگر یکی از این فایل‌ها از قبل در پوشه باشد، برنامه پیش از جایگزینی تأیید می‌گیرد. اگر کار را لغو کنی یا یک ویدیو از API اطلاعات کامل نگیرد، نتیجه به‌صورت جزئی/Unknown گزارش می‌شود؛ تاریخ حدسی جایگزین نمی‌شود.

---

## هزینه و سهمیه

YouTube Data API معمولاً به‌ازای هر درخواست مبلغ دلاری نمی‌گیرد؛ به‌جای آن سهمیهٔ روزانه دارد. صفحهٔ رسمی فعلی، سهمیهٔ پیش‌فرض ۱۰٬۰۰۰ واحد روزانه برای بیشتر endpointها را نشان می‌دهد. `channels.list`، `playlistItems.list` و `videos.list` هرکدام معمولاً ۱ واحد برای هر فراخوانی مصرف می‌کنند. سهمیه ممکن است تغییر کند؛ صفحهٔ رسمی مرجع نهایی است:

<https://developers.google.com/youtube/data/determine_quota_cost>

برای ۱۰۰ ویدیو از یک کانال، مسیر معمول تقریباً چنین است:

- یک `channels.list` برای گرفتن uploads playlist: ۱ واحد
- دو صفحهٔ `playlistItems.list` برای حداکثر ۱۰۰ شناسه: ۲ واحد
- دو دستهٔ `videos.list` برای metadata حداکثر ۱۰۰ شناسه: ۲ واحد
- **مجموع تقریبی: ۵ واحد برای هر کانال**

استثنا: لینک قدیمی `/c/...` ممکن است به `search.list` نیاز داشته باشد که بسیار پرهزینه‌تر است (طبق جدول رسمی ۱۰۰ واحد برای هر فراخوانی). از همین رو استفاده از `@handle` یا `/channel/UC…` بهتر است. سهمیهٔ واقعی و مصرف پروژه را در **Google Cloud Console → APIs & Services → YouTube Data API v3 → Quotas** بررسی کن.

---

## عیب‌یابی

### `API_KEY_INVALID`
کلید ناقص/اشتباه است یا از پروژهٔ دیگری کپی شده. کلید را دوباره کپی کن؛ فاصلهٔ ابتدا و انتها را پاک کن.

### `API_NOT_ENABLED`
YouTube Data API v3 را برای همان پروژه‌ای که کلیدش را وارد کرده‌ای فعال کن.

### `API_KEY_RESTRICTION`
محدودیت‌های کلید با برنامه سازگار نیستند. مطمئن شو API restriction روی YouTube Data API v3 تنظیم شده و Application restriction باعث مسدودشدن درخواست‌های دسکتاپ نشده باشد.

### `QUOTA_EXCEEDED`
سهمیهٔ پروژه تمام شده است. مقدار را در Google Cloud Console ببین و بعد از بازنشانی روزانه دوباره اجرا کن یا درخواست افزایش سهمیه بده. اجرای پشت‌سرهم با همان کلید راه‌حل نیست.

### `CHANNEL_NOT_FOUND` یا `UNSUPPORTED_CHANNEL_URL`
از لینک canonical استفاده کن: `https://www.youtube.com/@handle` یا `https://www.youtube.com/channel/UC…`. کانال حذف‌شده، خصوصی یا لینک ناقص ممکن است از API عمومی قابل‌خواندن نباشد.

### ویدیو `Unknown`
ممکن است ویدیو حذف/خصوصی شده باشد، API آن را برنگرداند، یا metadata عمومی نداشته باشد. برنامه تاریخ تقریبی را به‌عنوان تاریخ قطعی ثبت نمی‌کند.

---

## منابع رسمی

- YouTube Data API overview: <https://developers.google.com/youtube/v3/getting-started>
- Quota calculator: <https://developers.google.com/youtube/data/determine_quota_cost>
- `channels.list`: <https://developers.google.com/youtube/v3/docs/channels/list>
- `playlistItems.list`: <https://developers.google.com/youtube/v3/docs/playlistItems/list>
- `videos.list` / video resource: <https://developers.google.com/youtube/v3/docs/videos/list>
