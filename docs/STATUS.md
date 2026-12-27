# สถานะ Momo

อัปเดต 2026-12-27

## เสร็จแล้ว

- ช่วง 1: เข้าด้วยรหัส, Vanilla, Java อัตโนมัติ, เปิด/ปิด/รีสตาร์ต, console, Momo ดับแล้วกลับมาคุมต่อได้, tray, `.exe`
- repo: github.com/sorawitnookong/momo (private) commit ด้วยอีเมล noreply

## ช่วง 2 (กำลังทำ)

เขียนแล้ว เทสต์อัตโนมัติผ่าน:
- Paper, Fabric, Forge, NeoForge (`catalog.py`, `installer.py`) และ mod/plugin (`mods.py`)
- RAM min/max ตอนสร้างและแก้ทีหลัง
- กระดิ่งแจ้งเตือน (`notices.py`), บัญชี Momo (`auth.py`), พื้นที่ดิสก์
- หน้าเว็บ: เลือกบ้าน/บล็อกเวอร์ชัน/RAM (`houses.js`, `picker.js`), มุมขวาบน (`corner.js`), mod (`mods.js`), โลโก้กดกลับหน้าบ้าน

ที่เจ้าของขอเพิ่ม 2026-12-27:
- [ ] animation แบบ interactive และ micro-interaction ทั่วเว็บ
- [ ] checkbox เป็นสวิตช์เปิด/ปิด, ปุ่มมีสถานะ loading, optimistic UI

ยังต้องทำก่อนปิดช่วง 2:
- [ ] ลองหน้าเว็บจริงที่ 1366 และ 390 พิกเซล
- [ ] สร้างและเปิดเซิร์ฟจริงครบ 4 ชนิด: NeoForge 1.21.1, Forge 1.20.1, Paper, Fabric และโหลด mod จริง
- [ ] build `.exe` ใหม่, อัปเดต README, commit, push

## ช่วงถัดไป

- ช่วง 3: ตั้งค่าเซิร์ฟ, whitelist, backup/กู้คืน (ยังไม่มี อย่าใช้กับแมพสำคัญ), ลบเซิร์ฟ
- ช่วง 4: ลองบน notebook จริงกับเพื่อนผ่าน Radmin VPN
