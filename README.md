# Momo

เว็บจัดการเซิร์ฟ Minecraft ที่บ้าน เลือกเวอร์ชัน แล้ว Momo โหลดตัวเซิร์ฟกับ Java ที่ตรงกันให้เอง

## ใช้งาน (Windows)

เปิด `Momo.exe` แล้วหน้าเว็บจะเปิดที่ `http://127.0.0.1:8780/` ครั้งแรกให้ตั้งรหัสที่เครื่องนั้นก่อน

- **เปิดจากเครื่องอื่นในบ้าน:** `http://<IP ของเครื่องที่รัน Momo>:8780/` ถ้าเข้าไม่ได้ ให้อนุญาต Momo ใน Windows Firewall (Private network)
- **ปิด Momo:** คลิกขวาไอคอนข้างนาฬิกา > "เซฟแล้วปิด Momo" ทุกเซิร์ฟจะเซฟและปิดก่อน
- **Momo ดับกะทันหัน:** เซิร์ฟยังรันต่อ เปิด Momo ใหม่แล้วคุมต่อได้
- **ให้เพื่อนเข้าผ่าน Radmin VPN:** ใส่ `26.x.x.x:<port>` ในเกม ส่วนหน้า Momo เข้าผ่าน Radmin ไม่ได้

ห้ามเปิด port 8780 ออกอินเทอร์เน็ต เพราะเป็น HTTP ธรรมดาสำหรับใช้ในบ้าน

ข้อมูลและแมพอยู่ที่ `%LOCALAPPDATA%\Momo` แมพของแต่ละเซิร์ฟอยู่ใน `servers\<id>\files\world`

## ตอนนี้ทำได้

สร้าง เปิด ปิด รีสตาร์ต ดู console และพิมพ์คำสั่ง สำหรับ Vanilla 1.18.1 ขึ้นไป

ยังไม่มี: Paper, Fabric, Forge, NeoForge, mod, whitelist, backup และการลบเซิร์ฟจากหน้าเว็บ

## พัฒนา

ต้องมี [uv](https://docs.astral.sh/uv/)

```bat
uv run momo --no-tray
uv run pytest
packaging\build.bat
```

ฟอนต์ Mali ใช้ภายใต้ SIL Open Font License (`src/momo/web/fonts/OFL.txt`) Momo ไม่เกี่ยวข้องกับ Mojang หรือ Microsoft
