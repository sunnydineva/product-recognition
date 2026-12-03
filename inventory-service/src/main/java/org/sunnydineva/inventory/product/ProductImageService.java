package org.sunnydineva.inventory.product;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.CacheControl;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.stereotype.Service;
import org.sunnydineva.inventory.common.exception.NotFoundException;
import software.amazon.awssdk.auth.credentials.AwsBasicCredentials;
import software.amazon.awssdk.auth.credentials.StaticCredentialsProvider;
import software.amazon.awssdk.core.ResponseInputStream;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.s3.S3Client;
import software.amazon.awssdk.services.s3.S3Configuration;
import software.amazon.awssdk.services.s3.model.GetObjectRequest;
import software.amazon.awssdk.services.s3.model.GetObjectResponse;

import java.net.URI;
import java.time.Duration;
import java.util.regex.Pattern;

@Service
public class ProductImageService {
    private final ProductRepository products;
    private final String endpoint, bucket, accessKey, secretKey, region, imagePrefix;

    public ProductImageService(ProductRepository products,
            @Value("${app.r2.endpoint-url:}") String endpoint,
            @Value("${app.r2.bucket:}") String bucket,
            @Value("${app.r2.access-key-id:}") String accessKey,
            @Value("${app.r2.secret-access-key:}") String secretKey,
            @Value("${app.r2.region:auto}") String region,
            @Value("${app.r2.product-image-prefix:stovkvision-products}") String imagePrefix) {
        this.products = products;
        this.endpoint = endpoint;
        this.bucket = bucket;
        this.accessKey = accessKey;
        this.secretKey = secretKey;
        this.region = region;
        this.imagePrefix = imagePrefix;
    }

    public ResponseEntity<byte[]> getImage(Long id, String requestedVersion, String ifNoneMatch) {
        Product product = products.findById(id).orElseThrow(() -> new NotFoundException("Product not found: " + id));
        if (product.getImageKey() == null || product.getImageVersion() == null
                || !validStoredImageKey(product.getImageKey(), imagePrefix)
                || !product.getImageVersion().equals(requestedVersion)) {
            throw new NotFoundException("Product image not found");
        }
        String etag = '"' + product.getImageVersion() + '"';
        var headers = ResponseEntity.ok().cacheControl(
                CacheControl.maxAge(Duration.ofDays(365)).cachePrivate().immutable()).eTag(etag);
        if (ifNoneMatch != null && java.util.Arrays.stream(ifNoneMatch.split(","))
                .map(String::trim).anyMatch(value -> value.equals("*") || value.equals(etag)
                        || value.equals("W/" + etag))) {
            return ResponseEntity.<byte[]>status(HttpStatus.NOT_MODIFIED)
                    .headers(headers.build().getHeaders()).build();
        }
        try {
            if (endpoint.isBlank() || bucket.isBlank() || accessKey.isBlank() || secretKey.isBlank()) {
                throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "Image storage is unavailable");
            }
            try (S3Client s3 = S3Client.builder().endpointOverride(URI.create(endpoint))
                    .region(Region.of(region))
                    .credentialsProvider(StaticCredentialsProvider.create(AwsBasicCredentials.create(accessKey, secretKey)))
                    .serviceConfiguration(S3Configuration.builder().pathStyleAccessEnabled(true).build()).build();
                 ResponseInputStream<GetObjectResponse> object = s3.getObject(GetObjectRequest.builder()
                         .bucket(bucket).key(product.getImageKey()).build())) {
                GetObjectResponse metadata = object.response();
                Long contentLength = metadata.contentLength();
                if (!validObjectMetadata(metadata.contentType(), contentLength)) {
                    throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "Stored image is invalid");
                }
                byte[] bytes = object.readNBytes(50_001);
                if (!validImageLength(bytes.length, contentLength)) {
                    throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "Stored image is invalid");
                }
                return headers.contentType(MediaType.parseMediaType("image/webp")).body(bytes);
            }
        } catch (software.amazon.awssdk.services.s3.model.S3Exception missing) {
            if (missing.statusCode() != 404) {
                throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "Image storage is unavailable");
            }
            throw new NotFoundException("Product image not found");
        } catch (RuntimeException | java.io.IOException failure) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "Image is temporarily unavailable");
        }
    }

    static boolean validStoredImageKey(String key, String prefix) {
        return key != null && validPrefix(prefix)
                && key.matches(Pattern.quote(prefix) + "/[A-Za-z0-9_-]{1,128}\\.webp");
    }

    private static boolean validPrefix(String prefix) {
        return prefix != null && prefix.matches("[A-Za-z0-9][A-Za-z0-9._-]{0,127}"
                + "(/([A-Za-z0-9][A-Za-z0-9._-]{0,127}))*");
    }

    static boolean validObjectMetadata(String contentType, Long contentLength) {
        return "image/webp".equalsIgnoreCase(contentType) && contentLength != null
                && contentLength >= 1 && contentLength <= 50_000;
    }

    static boolean validImageLength(int bytesRead, long contentLength) {
        return bytesRead == contentLength && bytesRead > 0 && bytesRead <= 50_000;
    }
}
