variable "repositories" {
  description = "List of ECR repository names to create (Online Boutique services, load-generator, and rca-api)."
  type        = list(string)
  default = [
    "email-service",
    "product-catalog-service",
    "recommendation-service",
    "shopping-assistant-service",
    "shipping-service",
    "checkout-service",
    "payment-service",
    "currency-service",
    "cart-service",
    "frontend",
    "ad-service",
    "load-generator",
    "rca-api",
  ]
}

variable "image_retention_count" {
  description = "Number of tagged images to keep per repository (older images are purged)."
  type        = number
  default     = 10
}
