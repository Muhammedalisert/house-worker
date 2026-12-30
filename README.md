# House Worker (FastAPI + MongoDB + PyQt5)

Ev üyelerinin birbirine yapılacak iş atayabildiği, ortak alışveriş listesi yönetebildiği **FastAPI + MongoDB** backend ve **PyQt5 (Qt Designer)** masaüstü uygulamasıdır.

## Özellikler

- **Benzersiz Kullanıcı Adı & JWT Giriş:** `username` (büyük/küçük harf duyarsız) ve `email` MongoDB `unique` index ile korunur. `access_token` + `refresh_token` döner.
- **Brevo 6 Haneli E-posta Doğrulama:** Kayıt ve şifre sıfırlama işlemlerinde Brevo Transactional Email API ile 6 haneli kod gönderilir (kodlar MongoDB'de HMAC-SHA256 hash + 10 dk TTL ile saklanır).
- **Otomatik Artan Integer ID Yönetimi:** Tüm koleksiyonlar `counters` üzerinden integer ID (`1, 2, 3...`) kullanır ve tüm API işlemleri integer ID ile yürütülür.
- **Ev Yönetimi & Tek Yönetici Kuralı:**
  - Her doğrulanmış kullanıcı yeni bir ev oluşturabilir; evi oluşturan kişi otomatik olarak **evin tek yöneticisi (`admin`)** olur.
  - Sadece yönetici eve integer `user_id` ile üye ekleyebilir, çıkarabilir, ev adını güncelleyebilir, evi silebilir veya yöneticiliği devredebilir.
- **Görev Paylaşımı & Ortak Alışveriş Listesi:** Evdeki herkes birbirine görev atayabilir (veya genel görev açabilir), görevleri düzenleyebilir ve ortak alışveriş listesini kategori/durum filtreleriyle yönetebilir.
- **Profil Sekmesi:** Şifre güncelleme, ev ismi güncelleme ve eve kullanıcı ekleme işlemleri tek ekrandan yapılır.

---

## Kurulum ve Çalıştırma

### 1. Tüm Sistemi Docker Desktop ile Ayağa Kaldırma (Önerilen)

Tek komutla **MongoDB**, **FastAPI Backend**, **PyQt5 Uygulaması (noVNC)** ve **Qt Designer (noVNC)** container'ları derlenir ve başlatılır:

```bash
docker compose up -d --build
```

- **FastAPI Backend & Swagger:** http://localhost:8000/docs
- **PyQt5 Uygulaması (tarayıcıdan noVNC):** http://localhost:6080
- **Qt Designer (tarayıcıdan noVNC):** http://localhost:6081 *(kaydedilen `.ui` değişiklikleri doğrudan `frontend/ui/` klasörüne yazılır)*
- **MongoDB:** `mongodb://veyltech:Vt135246@localhost:27017/house_worker?authSource=admin`

### 2. Brevo API Anahtarı (`.env`)
Gerçek e-posta gönderimi için `.env` dosyasındaki Brevo alanlarını doldurun:

```env
BREVO_API_KEY=xkeysib-gercek-brevo-api-anahtariniz
BREVO_SENDER_EMAIL=brevo-dogrulanmis-gonderici@domain.com
BREVO_SENDER_NAME=House Worker
```

> **Geliştirme Modu Notu:** `BREVO_API_KEY` boş bırakılırsa uygulama hata vermez; 6 haneli doğrulama kodunu sunucu loguna yazar ve `APP_ENV=development` iken API yanıtında `dev_code` alanında döner.

### 3. FastAPI Sunucusunu Başlatma

```bash
source .venv/bin/activate
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- **Swagger UI (İnteraktif API Dokümantasyonu):** http://localhost:8000/docs
- **Sağlık Kontrolü:** http://localhost:8000/health

### 4. Testleri Çalıştırma

```bash
.venv/bin/pytest -v
```

---

## API Uç Noktaları (`/api/v1`)

### Kimlik Doğrulama (`/auth`)
| Metot | Yol | Açıklama |
| :--- | :--- | :--- |
| `POST` | `/auth/register` | Yeni kayıt oluşturur ve Brevo ile 6 haneli kod gönderir |
| `POST` | `/auth/verify-email` | 6 haneli kodu doğrular, hesabı açar ve JWT döner |
| `POST` | `/auth/resend-code` | Doğrulama kodunu yeniden gönderir (60 sn bekleme) |
| `POST` | `/auth/login` | Kullanıcı adı (veya e-posta) + şifre ile JWT giriş |
| `POST` | `/auth/refresh` | Refresh token ile yeni access token alır |
| `POST` | `/auth/forgot-password` | 6 haneli şifre sıfırlama kodu gönderir |
| `POST` | `/auth/reset-password` | 6 haneli kod ile yeni şifre belirler |
| `GET` | `/auth/me` | Giriş yapmış kullanıcının profil bilgisi (`id: int`) |
| `PATCH` | `/auth/change-password` | Mevcut şifreyi doğrulayarak şifre güncelleme *(Profil)* |
| `GET` | `/auth/users` | Doğrulanmış kullanıcıları integer `id` değerleriyle listele |

### Ev Yönetimi (`/houses`)
| Metot | Yol | Açıklama |
| :--- | :--- | :--- |
| `POST` | `/houses` | Yeni ev oluştur (oluşturan tek yönetici olur) |
| `GET` | `/houses` | Üyesi olduğum evleri listele |
| `GET` | `/houses/{house_id}` | Ev detayı ve üyeler |
| `PATCH` | `/houses/{house_id}` | Ev bilgilerini güncelle *(sadece yönetici)* |
| `DELETE` | `/houses/{house_id}` | Evi ve bağlı verileri sil *(sadece yönetici)* |
| `POST` | `/houses/{house_id}/members` | Eve üye ekle (`user_id: int`) *(sadece yönetici)* |
| `DELETE` | `/houses/{house_id}/members/{user_id}` | Evden üye çıkar (`user_id: int`) *(sadece yönetici)* |
| `POST` | `/houses/{house_id}/transfer-admin` | Yöneticiliği başka bir üyeye devret |
| `POST` | `/houses/{house_id}/leave` | Evden ayrıl *(yönetici dışındakiler)* |

### Görevler (`/houses/{house_id}/tasks`)
| Metot | Yol | Açıklama |
| :--- | :--- | :--- |
| `POST` | `/houses/{house_id}/tasks` | Evde görev aç (isteğe bağlı `assigned_to_id: int` ile ata) |
| `GET` | `/houses/{house_id}/tasks` | Görevleri listele (`status`, `priority`, `assigned_to_id`, `created_by_id`, `only_mine`) |
| `PATCH` | `/houses/{house_id}/tasks/{task_id}` | Görev durumunu, başlığını, önceliğini veya atanan kişiyi güncelle |
| `DELETE` | `/houses/{house_id}/tasks/{task_id}` | Görevi sil *(oluşturan veya ev yöneticisi)* |

### Alışveriş Listesi (`/houses/{house_id}/shopping`)
| Metot | Yol | Açıklama |
| :--- | :--- | :--- |
| `POST` | `/houses/{house_id}/shopping` | Alışveriş listesine ürün ekle (`assigned_to_id: int` isteğe bağlı) |
| `GET` | `/houses/{house_id}/shopping` | Listeyi getir (`is_purchased`, `category`) |
| `PATCH` | `/houses/{house_id}/shopping/{item_id}/toggle` | Alındı / alınmadı durumunu tek tıkla değiştir |
| `DELETE` | `/houses/{house_id}/shopping/purchased` | Alınmış tüm ürünleri listeden temizle |
| `DELETE` | `/houses/{house_id}/shopping/{item_id}` | Ürünü sil |

---

## PyQt5 Masaüstü Uygulaması (Qt Designer `.ui`)

Tüm arayüz ekranları saf **Qt Designer (`.ui`)** dosyaları olarak `frontend/ui/` altında yer alır ve `PyQt5.uic.loadUi` ile yüklenir:

- `frontend/ui/auth_window.ui` — Giriş, Kayıt Ol ve 6 Haneli Kod Doğrulama
- `frontend/ui/forgot_password_dialog.ui` — 6 Haneli Kod ile Şifre Sıfırlama
- `frontend/ui/main_window.ui` — Yapılacak İşler (`İşi Açan` & `Atanan Kişi`), Alışveriş Listesi, Ev ve Üyeler ve **Profil** (şifre güncelleme, ev ismi güncelleme, eve kullanıcı ekleme) sekmeleri
- `frontend/ui/create_house_dialog.ui` — Yeni Ev Oluşturma
- `frontend/ui/create_task_dialog.ui` — Görev Atama

Herhangi bir `.ui` dosyasını doğrudan **Qt Designer** ile açıp sürükle-bırak düzenleyebilirsiniz (nesne adlarını — örn. `btnLogin`, `tblTasks` — koruduğunuz sürece Python kodu otomatik çalışmaya devam eder).

### Masaüstü Uygulamasını Çalıştırma

Önce FastAPI backend'i başlatın, ardından ikinci bir terminalde:

```bash
source .venv/bin/activate
python -m frontend.app
```

> Farklı bir sunucu adresi için `HOUSE_WORKER_API_URL=http://127.0.0.1:8000 python -m frontend.app` kullanabilirsiniz.
