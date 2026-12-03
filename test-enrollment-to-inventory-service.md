# Ръчна проверка: Enrollment до Inventory

Изпълнявай командите **последователно в един Bash терминал** от корена на проекта. Проверката използва истински продукт и качва избраната от теб снимка в частното R2 хранилище. Не използвай тестов SKU, ако искаш да провериш свой продукт.

## 1. Влез в папката на проекта и провери нужните програми

```bash
cd /home/sunny/ss/projects/stockvision
command -v curl
command -v jq
```

Ако `jq` липсва, инсталирай го преди да продължиш.

## 2. Провери услугите

```bash
curl -fsS http://127.0.0.1:18101/api/yolo/health
echo
curl -fsS 'http://127.0.0.1:8080/api/inventory/v1/products?size=1'
echo
```

Първата заявка проверява YOLO, втората — Inventory API. Ако някоя команда приключи с грешка, спри тук и провери дали услугата работи.

## 3. Подготви видеото и данните за продукта

Пътят до видеото трябва да сочи към файл на този компютър. Крайната точка приема видеоклипове до 25 MiB. Въведи уникален SKU за новия продукт.

```bash
VIDEO='/пълен/път/до/видеото.mp4'
SKU='ВЪВЕДИ-УНИКАЛЕН-SKU'
NAME='Име на продукта'
INITIAL_QUANTITY=0
test -f "$VIDEO" || { echo "Не намирам файла: $VIDEO"; false; }
```

## 4. Изпрати видеото за анализ (Enrollment preview)

```bash
PREVIEW=$(curl -fsS -X POST \
  -F "video=@${VIDEO}" \
  -F "sku=${SKU}" \
  -F "name=${NAME}" \
  -F "initial_quantity=${INITIAL_QUANTITY}" \
  http://127.0.0.1:18101/api/yolo/products/preview) || exit 1
printf '%s\n' "$PREVIEW" | jq '{sku, session_id, extracted_frames, localized_frames, detections}'
SESSION_ID=$(printf '%s' "$PREVIEW" | jq -r '.session_id // empty')
test -n "$SESSION_ID" || { echo "Enrollment не върна сесия или кандидати."; false; }
```

Избери `image_id` на снимката, която искаш да използваш. Виж наличните `image_id` стойности с:

```bash
printf '%s\n' "$PREVIEW" | jq -r '.detections[] | [.image_id, .score, .sharpness] | @tsv'
```

## 5. Одобри избраните изображения и добави продукта

Въведи един или повече `image_id` от предишната команда в JSON списък:

```bash
IMAGE_IDS='["ВЪВЕДИ-image_id"]'
APPROVAL=$(jq -n \
  --arg session_id "$SESSION_ID" \
  --arg name "$NAME" \
  --argjson image_ids "$IMAGE_IDS" \
  --argjson initial_quantity "$INITIAL_QUANTITY" \
  '{session_id:$session_id, image_ids:$image_ids, name:$name, initial_quantity:$initial_quantity}')
printf '%s\n' "$APPROVAL" | curl -fsS -X POST \
  -H 'Content-Type: application/json' \
  --data-binary @- \
  http://127.0.0.1:18101/api/yolo/products/approve | jq .
```

Използвай същия SKU/сесия и избран `image_id` за качване на основната снимка:

```bash
IMAGE_ID=$(printf '%s' "$IMAGE_IDS" | jq -r '.[0]')
curl -fsS -X POST \
  -F "session_id=${SESSION_ID}" \
  -F "image_id=${IMAGE_ID}" \
  "http://127.0.0.1:18101/api/yolo/products/${SKU}/primary-image" | jq .
```

Очакваният първоначален отговор е `{"queued":true}`. Това означава, че снимката е приета за обработка, **не** че вече е качена в R2.

## 6. Изчакай потвърждението от Inventory

Следващият цикъл проверява до 3 минути дали Inventory е получил събитието и има `imageUrl`. Изпълни го целия:

```bash
IMAGE_URL=''
for attempt in $(seq 1 36); do
  PRODUCT=$(curl -fsS --get \
    --data-urlencode "sku=$SKU" \
    http://127.0.0.1:8080/api/inventory/v1/products/by-sku) || break
  IMAGE_URL=$(printf '%s' "$PRODUCT" | jq -r '.imageUrl // empty')
  if [ -n "$IMAGE_URL" ]; then
    printf '%s\n' "$PRODUCT" | jq '{id, sku, name, imageVersion, imageUrl}'
    break
  fi
  echo "Още няма снимка в Inventory (проверка $attempt/36)..."
  sleep 5
done
test -n "$IMAGE_URL" || { echo "Снимката не стигна до Inventory за 3 минути."; false; }
```

## 7. Провери, че Inventory връща самия файл

```bash
curl -fsS -D /tmp/inventory-image-headers.txt \
  "http://127.0.0.1:8080${IMAGE_URL}" \
  -o /tmp/inventory-primary-image.webp
grep -iE '^(HTTP/|content-type:|content-length:|etag:|cache-control:)' \
  /tmp/inventory-image-headers.txt
file /tmp/inventory-primary-image.webp
```

Трябва да получиш HTTP `200`, тип `image/webp` и WebP файл с размер до 50 KB.

## 8. Провери визуално в Inventory UI

Отвори екрана за наличности и потърси продукта по SKU:

```text
http://127.0.0.1:8080/api/inventory/ui/
```

Снимката трябва да се вижда при продукта. Ако API проверката успее, но снимката не се вижда в екрана, презареди страницата и провери отново.

## Ако проверката спре

- Ако YOLO върне грешка вместо `{"queued":true}`, провери избрания файл и дали услугата работи.
- Ако заявката е приета, но след 3 минути няма `imageUrl`, провери дневниците на YOLO, Kafka и Inventory. Отговорът `queued` сам по себе си не доказва завършена доставка.
- Не извеждай съдържанието на `.env` или ключовете за R2 в терминал/чат.

## Предишна проверка

На 3 декември 2026 г. беше проверен сървърният поток с генерирана снимка и тестов продукт `TEST-6c4a41f7` (Inventory ID `17`). YOLO прие снимката, тя беше качена в R2, събитието стигна до Inventory, а Inventory върна WebP от 49 640 байта с HTTP `200`. Доставката на този тестов запис беше задействана ръчно от отделен Python процес; автоматичното завършване от фоновия работник не беше потвърдено.

Продуктът „Баофенг“ (Inventory ID `20`) не беше част от тази проверка и снимката му остава отделна. За него изпълни стъпки 4–8 с неговия SKU и желаната снимка.
