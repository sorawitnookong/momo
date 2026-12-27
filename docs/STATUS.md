# สถานะ Momo

อัปเดต 2026-12-27

## เสร็จแล้ว

- ช่วง 1: เข้าด้วยรหัส, Vanilla, Java อัตโนมัติ, เปิด/ปิด/รีสตาร์ต, console, Momo ดับแล้วกลับมาคุมต่อได้, tray, `.exe`
- ช่วง 2:
  - Paper, Fabric, Forge, NeoForge (`catalog.py`, `installer.py`) และ mod/plugin (`mods.py`)
  - RAM min/max ตอนสร้างและแก้ทีหลัง, กระดิ่ง (`notices.py`), บัญชี (`auth.py`), พื้นที่ดิสก์
  - หน้าเว็บ: `houses.js` รูปบ้าน, `picker.js` ตัวเลือก, `corner.js` กระดิ่งกับบัญชี, `mods.js`, `motion.js` animation และปุ่ม loading
  - optimistic UI: ปุ่มเปิด/ปิด/รีสตาร์ต (`guess` ใน `app.js`), สวิตช์และลบ mod, โปรไฟล์ ถ้าเซิร์ฟเวอร์ปฏิเสธจะเด้งกลับ

ลองกับของจริงแล้ว (สร้าง เปิด พิมพ์ไทย ปิดแบบเซฟ): Fabric 1.21.1, NeoForge 1.21.1, Forge 1.20.1, Paper 1.21.1
NeoForge กับ Forge เปิดโดยมี mod FerriteCore อยู่ด้วย ส่วน Fabric ยังไม่ได้ลองกับ mod และ Paper ยังไม่ได้ลองกับ plugin

## ยังไม่ได้ลอง

- บน notebook จริง, เข้าเว็บจากเครื่องอื่นใน LAN, ผู้เล่นจริงเข้าเกม (รวมแจ้งเตือนเข้า/ออก)

## ช่วงถัดไป

- ช่วง 3: ตั้งค่าเซิร์ฟ, whitelist, backup/กู้คืน (ยังไม่มี อย่าใช้กับแมพสำคัญ), ลบเซิร์ฟ
- ช่วง 4: ลองบน notebook จริงกับเพื่อนผ่าน Radmin VPN

## ข้อควรรู้

- build ทับ `dist\Momo.exe` ไม่ได้ถ้าเปิดอยู่ ให้ปิดจากไอคอนข้างนาฬิกาก่อน
- เทสต์ด้วย Playwright: ห้ามใช้ `time.sleep` ตอนรอคำตอบที่ปลอมด้วย `route` ให้ใช้ `page.wait_for_timeout`
