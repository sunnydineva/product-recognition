import unittest
from unittest.mock import Mock, patch
import sys

import cv2
import numpy as np

from enrollment.product_images import _image_key_prefix, optimize_webp


class ProductImageTests(unittest.TestCase):
    def test_optimizes_to_webp_and_bounds_dimensions(self):
        image = np.full((900, 600, 3), 120, dtype=np.uint8)
        ok, encoded = cv2.imencode(".png", image)
        self.assertTrue(ok)
        result = optimize_webp(encoded.tobytes())
        decoded = cv2.imdecode(np.frombuffer(result, dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertLessEqual(max(decoded.shape[:2]), 512)
        self.assertLessEqual(len(result), 50_000)

    def test_rejects_invalid_image(self):
        with self.assertRaises(ValueError):
            optimize_webp(b"not an image")

    def test_image_key_prefix_is_configurable_and_validated(self):
        with patch.dict("os.environ", {}, clear=False):
            import os
            os.environ.pop("R2_PRODUCT_IMAGE_PREFIX", None)
            self.assertEqual(_image_key_prefix(), "stovkvision-products")
        with patch.dict("os.environ", {"R2_PRODUCT_IMAGE_PREFIX": "catalog/primary"}):
            self.assertEqual(_image_key_prefix(), "catalog/primary")
        for invalid in ("", "/leading", "trailing/", "a//b", "../private"):
            with self.subTest(prefix=invalid), patch.dict("os.environ", {"R2_PRODUCT_IMAGE_PREFIX": invalid}):
                with self.assertRaises(ValueError):
                    _image_key_prefix()

    def test_downscales_high_entropy_images_until_under_50kb(self):
        image = np.random.default_rng(42).integers(0, 256, (600, 800, 3), dtype=np.uint8)
        ok, encoded = cv2.imencode(".png", image)
        self.assertTrue(ok)
        result = optimize_webp(encoded.tobytes())
        decoded = cv2.imdecode(np.frombuffer(result, dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertLessEqual(max(decoded.shape[:2]), 512)
        self.assertLessEqual(len(result), 50_000)

    def test_inventory_lookup_precedes_private_upload_and_kafka_publish(self):
        requests = Mock()
        requests.get.return_value.json.return_value = {"id": 9, "sku": "SKU"}
        requests.get.return_value.raise_for_status.return_value = None
        s3 = Mock()
        boto3 = Mock()
        boto3.client.return_value = s3
        producer = Mock()
        events = Mock()
        events.get_producer.return_value = producer
        botocore_config = Mock()
        botocore_config.Config.return_value = object()
        with patch.dict(sys.modules, {"requests": requests, "boto3": boto3, "events.kafka_producer": events,
                                     "botocore": Mock(), "botocore.config": botocore_config}), \
                patch.dict("os.environ", {"R2_ENDPOINT_URL": "https://r2.example", "R2_ACCESS_KEY_ID": "key",
                                           "R2_SECRET_ACCESS_KEY": "secret", "R2_BUCKET": "private"}):
            from enrollment.product_images import _upload_and_publish
            _upload_and_publish("SKU", b"webp", "stovkvision-products/a.webp", "v1")
        requests.get.assert_called_once()
        botocore_config.Config.assert_called_once_with(
            connect_timeout=5, read_timeout=20,
            retries={"max_attempts": 1, "mode": "standard"})
        s3.put_object.assert_called_once_with(Bucket="private", Key="stovkvision-products/a.webp",
                                               Body=b"webp", ContentType="image/webp")
        producer.send_product_image_updated.assert_called_once_with(9, "stovkvision-products/a.webp", "v1")

    def test_missing_inventory_product_does_not_upload_object(self):
        requests = Mock()
        requests.get.return_value.raise_for_status.side_effect = RuntimeError("not found")
        boto3 = Mock()
        with patch.dict(sys.modules, {"requests": requests, "boto3": boto3}), \
                patch.dict("os.environ", {"R2_ENDPOINT_URL": "https://r2.example"}):
            from enrollment.product_images import _upload_and_publish
            with self.assertRaises(RuntimeError):
                _upload_and_publish("SKU", b"webp", "stovkvision-products/a.webp", "v1")
        boto3.client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
