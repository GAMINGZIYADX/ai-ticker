// Scans the I2C bus (SDA=A4, SCL=A5) and prints every responding address.
#include <Wire.h>

void setup() {
  Wire.begin();
  Serial.begin(115200);
}

void loop() {
  Serial.println(F("SCAN START"));
  byte found = 0;
  for (byte addr = 1; addr < 127; addr++) {
    Wire.beginTransmission(addr);
    if (Wire.endTransmission() == 0) {
      Serial.print(F("FOUND 0x"));
      if (addr < 16) Serial.print('0');
      Serial.println(addr, HEX);
      found++;
    }
  }
  Serial.print(F("SCAN DONE, devices: "));
  Serial.println(found);
  delay(2000);
}
