# הסטודיו בענן: Cloud Run + Cloud SQL

הסטודיו עובד מכל מקום, גם כשהמחשב כבוי. נכנסים אליו עם קוד כניסה (`STUDIO_TOKEN`).

- **שירות:** `sportreel-studio-staging` בפרויקט `sportreel-test-lab` (us-central1). הדומיין המיועד: `studio.d2ryf.com`.
- **מסד הנתונים:** סכמה נפרדת בשם `ground_truth` ותפקיד `gt_studio`, בלי הרשאת מחיקה. לפייפליין אין גישה לסכמה.
- **סרטונים:** מתנגנים ישירות מ־R2 בקישור זמני, עם טוקן לקריאה בלבד. אל תשתמש במפתחות של הפייפליין, שיש להם הרשאת כתיבה.
- **משתני סביבה:** `STUDIO_DB_URL`, `STUDIO_TOKEN`, `STUDIO_SERVERLESS=1`, `STUDIO_ALLOWED_HOSTS`, `STUDIO_CLOUD_INCLUDE=DJI`, `STUDIO_CLOUD_R2_*`. הסודות נשמרים ב־Secret Manager בלבד.
- **כתובות:** הסטודיו עונה רק לכתובות שב־`STUDIO_ALLOWED_HOSTS`. כל כתובת אחרת נחסמת.
- **פריסה:** נקודת הכניסה שאיתה השירות רץ בענן אינה במאגר הזה, ולכן `deploy.yml` לא מעדכן אותו.

## העברת הנתונים מהמחשב (פעם אחת)
אחרי שהכתובת עובדת, הרץ במחשב, מתוך התיקייה `annotation-studio`:
```powershell
node --env-file=.studio-cloud.env scripts\migrate-to-cloud.mjs --url https://studio.d2ryf.com --code הקוד-שלך
```
- הסקריפט קורא את הקטלוג המקומי בלבד ולא משנה אותו.
- הענן מקבל את הנתונים **רק אם מסד הנתונים בענן ריק**, ובודק כל טבלה אחרי הייבוא.
- אם עבדת כבר בסטודיו בענן לפני ההעברה, הייבוא ייחסם (`IMPORT_TARGET_NOT_EMPTY`) כדי לא לדרוס נתונים. במקרה כזה פנה אליי.

## מעקב BOX אוטומטי בענן: הרשאת CORS לדלי R2
המעקב האוטומטי קורא את פיקסלי הווידאו בדפדפן. במחשב זה עובד בלי שום הגדרה. בכתובת בענן הווידאו מגיע ישירות מ־R2, ולכן הדלי צריך לאשר קריאה מהכתובות של הסטודיו. בלי ההרשאה הסטודיו מציג הודעה, וה־BOX נשמר רק בפריים שציירת.

ההגדרה לא נוגעת בסרטונים. היא רק מתירה לדפדפן לקרוא אותם מהכתובות האלה.

1. Cloudflare ← **R2** ← הדלי `sportreel` ← **Settings** ← **CORS Policy** ← **Add CORS policy**.
2. הדבק:
   ```json
   [
     {
       "AllowedOrigins": ["https://studio.d2ryf.com", "https://sportreel-studio-staging-fmgnh3sbfa-uc.a.run.app"],
       "AllowedMethods": ["GET", "HEAD"],
       "AllowedHeaders": ["Range"],
       "ExposeHeaders": ["Content-Length", "Content-Range", "Accept-Ranges"],
       "MaxAgeSeconds": 3600
     }
   ]
   ```
3. שמור, ורענן את הסטודיו.

## עותקי צפייה קלים (720p) במקום 4K
המקוריים הם 4K ב־60 פריימים לשנייה, בערך 167 Mb/s, ולכן כבדים מדי לצפייה רציפה. הסטודיו מנגן עותק 720p (בערך 4 Mb/s) כשהוא קיים. כל סימון נשאר זהה, כי לעותק יש בדיוק אותם פריימים ואותו קצב. הסקריפט בודק זאת לפני ההעלאה.

**איפה נשמרים העותקים:** בדלי הקיים `sportreel`, בתיקייה `studio/previews/` בלבד. לא נוצר דלי חדש.

**איך המקוריים מוגנים** (הבידוד נאכף על ידי R2 עצמו, לא רק על ידי הקוד):
- כל העלאה נעשית עם **הרשאה זמנית** (שעה) שנחתמת במחשב שלך. ההרשאה מתירה **פעולה אחת בלבד**, `PutObject`, ו**רק** תחת `studio/previews/`. עם ההרשאה הזו R2 מסרב לכתוב, לדרוס, למחוק או אפילו לקרוא קובץ מקור.
- כל העלאה היא "יצירה בלבד" (`If-None-Match: *`): R2 מסרב לדרוס עותק שכבר קיים.
- הקוד מסרב לשלוח בכלל בקשה לנתיב מחוץ ל־`studio/previews/`.
- הסטודיו עצמו (באתר) רק קורא, עם הטוקן לקריאה בלבד.
- קטלוג הסטודיו סורק רק את `raw/` ו־`processed/`, ולכן העותקים לא מופיעים כ"סרטונים".

### שלב א: מפתח־אב לחתימה (Cloudflare)
1. **R2** ← **Manage API tokens** ← **Create API token**.
2. **Permissions**: **Object Read & Write**. **Specify bucket**: `sportreel` בלבד.
3. **TTL**: קבע תאריך תפוגה קרוב, למשל שבוע. אפשר ליצור מפתח חדש בכל פעם שצריך.
4. שמור את ה־Access Key ID וה־Secret.
5. **חשוב:** למפתח הזה יש הרשאת כתיבה לכל הדלי. הוא משמש **רק לחתימה מקומית** של ההרשאה הזמנית ואף פעם לא נשלח ל־R2. לכן:
   - הוא לא נכנס ל־Cloud Run.
   - הוא לא נכנס ל־`.studio-cloud.env`.
   - הוא נשמר בקובץ נפרד `.studio-previews.env`. אחרי ההרצה מוחקים את הקובץ, ובסוף מבטלים את הטוקן ב־Cloudflare.

### שלב ב: יצירת העותקים במחשב שלך
1. צור בתיקייה `annotation-studio` את הקובץ `.studio-previews.env`:
   ```
   STUDIO_PREVIEW_PARENT_ACCESS_KEY_ID=...
   STUDIO_PREVIEW_PARENT_SECRET_ACCESS_KEY=...
   ```
2. בדיקה יבשה, שלא כותבת כלום:
   ```powershell
   node --env-file=.studio-cloud.env --env-file=.studio-previews.env scripts\make-previews.mjs --dry-run
   ```
3. **קודם סרטון אחד (פיילוט):**
   ```powershell
   node --env-file=.studio-cloud.env --env-file=.studio-previews.env scripts\make-previews.mjs --only DJI_20260724103751_0165_D
   ```
   - בשורה `OK` מופיע "original unchanged (etag …)". הסקריפט קורא את הגודל ואת ה־ETag של המקור לפני ההעלאה ואחריה. אם משהו השתנה, הוא עוצר מיד (`STOP`) ולא ממשיך.
   - בסטודיו: פתח את הסרטון. הניגון אמור להיות חלק. הסימונים הקיימים אמורים לשבת על אותם רגעים ואותו גולש, כי לעותק אותם פריימים בדיוק.
4. **אחרי שהפיילוט תקין, כל הסרטונים** (בערך דקה לכל סרטון). הרצה חוזרת מדלגת על מה שכבר נוצר:
   ```powershell
   node --env-file=.studio-cloud.env --env-file=.studio-previews.env scripts\make-previews.mjs
   ```
5. מחק את `.studio-previews.env` ובטל את הטוקן ב־Cloudflare.

### שלב ג: האתר
- אין צורך בשום הגדרה. הסטודיו באתר מוצא את העותקים לבד, עם הטוקן לקריאה בלבד הקיים.
- כל עוד לסרטון אין עותק, הוא מנוגן מהמקור.
- `STUDIO_CLOUD_PREVIEWS=0` מכבה את השימוש בעותקים.
- הרשאת ה־CORS של הדלי `sportreel` כבר מכסה גם את העותקים (נדרשת למעקב ה־BOX).

## אבטחה
- **גיבוי:** הנתונים נמצאים ב־Cloud SQL. בדוק במופע שגיבוי אוטומטי ושחזור לנקודת זמן מופעלים.
