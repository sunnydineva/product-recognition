# StockVision

**Визуално управление на наличности**

Primary address: https://stockvision.my-expenses.xyz

Legacy alias: https://ai-product-recognition.my-expenses.xyz

## Sign-in and access

The public application is protected by Cloudflare Access. Its access policy
allows only email addresses explicitly included in the Access allowlist; that
list is maintained in Cloudflare and is not stored in this repository.

The configured identity providers are Google and Facebook. Facebook sign-in is
restricted to developers; Google is available to the other permitted users.

A Python-based AI system for detecting, recognizing, and tracking products in warehouse environments.

The system uses computer vision to identify products from images and video streams.
Recognition can request stock adjustments from the Java Inventory Service via Kafka.
Applied movements are visible in inventory history.

The local project directory is `/home/sunny/ss/projects/stockvision`. The Docker
Compose project remains `ai-service`, with existing database names, volumes,
container names and Kafka/Avro identifiers preserved for data compatibility.

## System Architecture

```mermaid
flowchart TD
    A["Camera / Images"] --> B["Python AI Service"]

    subgraph AI["AI Processing Pipeline"]
        B --> C["YOLO11s - Object Detection"]
        C --> D["ByteTrack - Object Tracking"]
        D --> E["DINOv2 - Feature Extraction"]
        E --> F["FAISS - Product Matching"]
        F --> G["OCR - Label Verification"]
    end

    G --> H["FastAPI - Recognition Results"]
    H --> I["Java Inventory Service"]

    I --> J[("PostgreSQL")]
    I --> K{"Stock below threshold?"}

    K -->|Yes| L["Low Stock Alert"]
    K -->|No| M["Continue Monitoring"]

    L --> N["Dashboard / Notifications"]
```


## Tech Stack

### Current Technologies

- **Python 3.10** — Main programming language
- **FastAPI** — REST API framework
- **Ultralytics YOLO11s** — Object detection and model fine-tuning
- **PyTorch** — Deep learning framework
- **DINOv2** — Visual feature extraction and product representation
- **FAISS** — Similarity search for product identification
- **OCR** — Product label and text recognition
- **ByteTrack** — Multi-object tracking
- **Docker** — Containerization and deployment
- **Java Inventory Service** — Inventory management and stock monitoring
- **PostgreSQL** — Product and inventory data storage

## Project Structure
![System Architecture](docs/architecture.svg)
### Directory Structure

```text
ai-service/
├── README.md
├── .gitignore
└── yolo-service/
    ├── main.py
    ├── train.py
    ├── yolo11s.pt
    ├── dataset/
    │   └── merilka-50ml/
    │       ├── data.yaml
    │       ├── images/
    │       │   ├── train/
    │       │   └── val/
    │       └── labels/
    │           ├── train/
    │           └── val/
    └── runs/
```

> Model weights, datasets, and training outputs are stored locally and excluded from Git.

## YOLO Service

The YOLO service detects and localizes products in images using the YOLO11s object detection model.

The pretrained model can be fine-tuned on custom product datasets to recognize warehouse-specific products.

### Run the API

Navigate to the `yolo-service` directory:

```bash
cd yolo-service
uvicorn main:app --host 127.0.0.1 --port 18101 --reload
```

Swagger UI:

http://127.0.0.1:18101/yolo/docs

### API Endpoints

The YOLO service exposes the following REST API endpoints:

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/yolo/detect` | Detects objects in an uploaded image. |
| POST | `/api/yolo/track` | Tracks objects across sequential frames using ByteTrack. |
| GET | `/api/yolo/health` | Returns the service health status. |
| GET | `/api/yolo/names` | Returns the available YOLO model classes. |

Full interactive API documentation is available through Swagger UI:

**http://127.0.0.1:18101/yolo/docs**

> **Note:** The `/api/yolo/track` endpoint currently accepts individual images. Tracking across frames requires sequential requests, and multi-camera session management is not yet implemented. See [AI route compatibility](ai-service/ROUTES.md) for all routes and legacy aliases.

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

Additional annotated images and testing on unseen products are required before using the model in a production warehouse environment.

## Java Inventory Service Integration

The Python AI Service will provide product recognition results to a separate Java Inventory Service.

The Java service will be responsible for:

- Maintaining product and inventory records
- Processing product detection and counting results
- Monitoring stock levels
- Comparing quantities against minimum stock thresholds
- Generating low-stock alerts
- Providing inventory information to a dashboard or other applications

> This is a proposed integration format, not an implemented API contract.

Visible product counts do not necessarily represent total warehouse inventory. The Java service will need to distinguish observed shelf quantities from actual inventory records.


## Development Status

- **YOLO Service:** see [Current Status](ai-service/yolo-service/README.md#current-status)
- **DINOv2 Service:** see [TODO — Product Recognition](ai-service/dinov2-service/README.md#todo--product-recognition)
- **Inventory Service:** not yet documented

## Project Goal

Build a modular, scalable AI-powered product recognition system that supports warehouse inventory monitoring.

The long-term goal is to combine computer vision with inventory management to improve product visibility, detect low-stock situations, and support timely replenishment decisions.
