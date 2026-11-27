## Product Enrollment

The YOLO service includes a product enrollment workflow that allows users to register new products using a mobile phone
camera.

### Architecture

```mermaid

flowchart LR
    subgraph EN["Product Enrollment"]
        direction TB
        A["Phone + SKU"] --> B["OpenCV Cropping"]
        B --> C["Select & Approve"]
        C --> D["DINOv2"]
    end

    subgraph RE["Checkout Recognition"]
        direction TB
        E["Checkout Camera"] --> F["YOLO + ByteTrack"]
        F --> G["Best Product Crop"]
        G --> H["DINOv2"]
    end

    D --> DB[("PostgreSQL + pgvector")]
    DB --> S["Similarity Search"]
    H --> S
    S --> SKU["SKU → Java Backend"]
```

## Object Detection and Tracking

### Temporary browser recognition table

`/camera` shows the latest 50 updated tracks with columns for the track ID, the
top matched SKU, optional AI enrollment name and note, similarity (displayed as
a percentage, not a confidence probability), Bulgarian recognition status, and
event time.
A new browser session clears the table; stopping retains it. Recognition calls,
stock publishing behavior and frame pacing are unchanged.

WebSocket messages carry `recognition_events`: a list of
`{track_id, status, time}` updates, with `sku`, `similarity`, and optional
`name`/`note` on `matched`. Statuses are `sent`, `matched`, `unknown` and `error`;
missing or malformed recognition results are errors, not unknown products. Time
is UTC ISO 8601, displayed in browser-local time. SKU summaries are capped at
256 characters, names at 255 and notes at 2000.
The thread-safe transport queue holds 100 updates and drops the oldest on overflow.
This is a best-effort live display, not a durable recognition history.

Events are pushed as soon as the recognition worker records them, independent of
frame responses, so a result is not delayed until the next frame. After the
camera stops, the browser keeps the socket open while tracks submitted with
`sent` are still pending (short idle grace after the last result, 120 s maximum),
so late `matched`/`unknown`/`error` rows can still appear. Closing the page or
losing the connection still loses pending results; `sent` does not imply
completion. No additional recognition calls or polling are performed.

The YOLO service detects and tracks objects in images and videos using YOLO11s and ByteTrack.

Its primary purpose is to locate products at the checkout, extract product crops, and eventually send them to DINOv2 for
recognition.

### Detection and Tracking Pipeline

```mermaid
flowchart LR
    A["Image / Video"] --> B["YOLO11s"]
    B --> C["Object Detection"]
    C --> D["ByteTrack"]
    D --> E["Object Cropping"]
    E --> F["BestCropSaver"]
    F -.-> G["DINOv2 Encoder"]
    G -.-> H["pgvector Search"]
    H -.-> I["Recognized SKU"]
```

### Implementation

The enrollment functionality is implemented in the `enrollment/` package:

| File                     | Responsibility                                           |
|--------------------------|----------------------------------------------------------|
| `api.py`                 | FastAPI endpoints for detection and tracking             |
| `detection/crop.py`      | Extract object crops from bounding boxes                 |
| `detection/best_crop.py` | Save the best-quality crop for each tracked object       |
| `routes.py`              | FastAPI endpoints for preview and approval               |
| `video.py`               | Extract frames from uploaded videos                      |
| `localization.py`        | Locate and crop products using OpenCV                    |
| `selection.py`           | Score crops and select diverse images                    |
| `sessions.py`            | Manage temporary enrollment sessions                     |
| `encoding.py`            | Convert selected images into DINOv2 embeddings, if added |
| `static/enroll.html`     | Mobile-friendly enrollment interface                     |
| `static/enroll.js`       | Camera recording, preview, selection and approval        |

Enrollment accepts an optional display name and note alongside SKU. These are
AI-side recognition hints only; inventory remains the canonical owner. The
approval event sends the name (falling back to SKU when blank), barcode and note.

The shared home page `/` links to `/enroll`, `/camera` and `/api/inventory/ui/`.
Use the shared tunnel hostname for cross-service links.

Enrollment also accepts optional `initial_quantity` (integer 0–2147483647,
default 0). Preview stores it in the session; approve may override it, including
with zero. It is sent as `ProductCreationRequested.initialQuantity`, not stored
as AI stock. Inventory uses it only when creating a new SKU. Re-enrolling an
existing SKU never changes its stock; use the inventory manual correction UI.
Image/embedding counts are unrelated to quantity. No schema migration is needed.

Mobile enrollment uses three separate steps: capture (no SKU required), product
details, and image selection/approval. A recording stays in browser memory until
preview upload; reload discards it. Recording stops manually or after 12 seconds,
releases camera tracks, and rejects empty/over-25-MiB clips. Optional name/note are
collapsed. Back navigation preserves clip and fields. Changing SKU requires a new
preview session; other metadata is sent on approval. Failed uploads keep the clip
for retry. Existing preview sessions expire via server TTL (no DELETE route).
Successful approval disables repeat submission and offers the next product.
Approval confirms AI persistence, not Kafka delivery or inventory application.
An interrupted approval can still have reached the server; check the product
before retrying. Hardware/mobile browser recording remains a manual check.

Offline UI regression test: `node tests/test_enroll_ui.cjs` from `ai-service/`.

### API Endpoints

| Method | Endpoint                | Description                                             |
|--------|-------------------------|---------------------------------------------------------|
| GET    | `/enroll`               | Open the enrollment interface                           |
| POST   | `/api/yolo/products/preview` | Process video and return selected product crops         |
| POST   | `/api/yolo/products/approve` | Validate selected images against the enrollment session |
| POST   | `/api/yolo/detect`           | Detect objects in a single image                        |
| POST   | `/api/yolo/track`            | Track objects and extract crops from an image           |
| POST   | `/api/yolo/track-video`      | Track objects in video and save the best crop per track |
| GET    | `/api/yolo/health`           | Check service health                                    |
| GET    | `/api/yolo/names`            | Return YOLO model class names                           |

Swagger: `/yolo/docs`. See [full route map and compatibility](../ROUTES.md),
including camera HTTP/WebSocket routes and unchanged HTML pages.

### Current Status

**Implemented:**

- YOLO11s object detection
- ByteTrack object tracking
- Bounding box extraction
- Object cropping
- Best-crop selection per tracked object in uploaded videos

**Planned:**

- Send selected product crops to DINOv2
- Search stored embeddings using pgvector
- Resolve recognized products to SKU
- Integrate recognition results with the Java backend

Temporary enrollment sessions expire after 30 minutes. Session metadata is currently stored in process memory, so
sessions do not survive an application restart.

## Product Enrollment

The YOLO service includes a product enrollment workflow that allows users to register new products using a mobile phone
camera.

### Enrollment Pipeline

```mermaid
flowchart LR
    A["Barcode / SKU"] --> B["12-second Video"]
    B --> C["Frame Extraction"]
    C --> D["OpenCV Localization"]
    D --> E["Crop Selection"]
    E --> F["User Approval"]
    F --> G["DINOv2 Embeddings"]
    G --> H[("PostgreSQL + pgvector")]
```

### Implementation

The enrollment functionality is implemented in the `enrollment/` package:

| File                 | Responsibility                                                       |
|----------------------|----------------------------------------------------------------------|
| `routes.py`          | FastAPI endpoints for preview and approval                           |
| `video.py`           | Extract frames from uploaded videos                                  |
| `localization.py`    | Locate and crop products using OpenCV                                |
| `selection.py`       | Score crops and select diverse images                                |
| `sessions.py`        | Manage temporary enrollment sessions                                 |
| `encoding.py`        | Convert selected images into DINOv2 embeddings (planned integration) |
| `static/enroll.html` | Mobile-friendly enrollment interface                                 |
| `static/enroll.js`   | Camera recording, preview, selection and approval                    |

### API Endpoints

| Method | Endpoint                | Description                                             |
|--------|-------------------------|---------------------------------------------------------|
| GET    | `/enroll`               | Open the enrollment interface                           |
| POST   | `/api/yolo/products/preview` | Process video and return selected product crops         |
| POST   | `/api/yolo/products/approve` | Validate selected images against the enrollment session |

> **Note:** After successful approval, a `ProductCreationRequested` Kafka event is published
> (see `ai-pr-event-contracts`).

## Live Camera — YOLO + ByteTrack

Run real-time object detection and tracking using a connected webcam.

From the `yolo-service` directory:

```bash
../.venv/bin/yolo track model=models/yolo11s.pt source=0 tracker=bytetrack.yaml show=True
```

**Note:** Close browser tabs or applications using the webcam before starting YOLO. If the camera is busy, OpenCV may
fail to open `/dev/video0`.

This command runs YOLO tracking directly from the terminal. Product SKU recognition through DINOv2 is not yet integrated
into this live camera workflow.

### Model Training

The YOLO11s model can be fine-tuned using a custom annotated dataset.

Start training:

```bash
python train.py
```

Current training dataset configuration:

```text
dataset/merilka-50ml/data.yaml
```

Training generates model weights:

- `best.pt` — Best model checkpoint based on validation performance
- `last.pt` — Model checkpoint from the final training epoch

### Run Inference

Test the fine-tuned model using the YOLO command-line interface:

```bash
yolo predict \
  model=runs/detect/runs/products_v1-5/weights/best.pt \
  source=dataset/merilka-50ml/images/val/5.jpg \
  conf=0.25 \
  save=True
```

The prediction output includes detected product classes, bounding boxes, and confidence scores.

### Model Limitations

The initial model was trained using a very small dataset and is intended for technical validation.

Additional annotated images and testing on unseen products are required before using the model in a production warehouse
environment.

### Current Status

**Implemented and tested:**

- Mobile camera recording
- 12-second video capture
- Video frame extraction using OpenCV
- OpenCV-based product localization
- Crop quality scoring and diverse image selection
- Temporary enrollment session storage
- User preview and manual image selection
- Approval validation API
- DINOv2 encoding tested independently with a real product crop (384-dimensional embedding)

**In progress:**

- Integration of DINOv2 encoding into the enrollment approval API
- Product and embedding persistence in PostgreSQL using pgvector

**Planned:**

- Improvements to product localization and crop selection
- Product similarity search using stored embeddings

### Temporary Sessions

Enrollment previews are stored in temporary sessions.

- Each session contains selected product images and their identifiers.
- Users can review and approve images before enrollment.
- Sessions expire after 30 minutes.
- Session metadata is currently stored in process memory.
- Sessions do not survive an application restart.

Currently, the approval endpoint validates the selected images but does not yet save products or embeddings to the
database.
