# ======================================================
# VARIABLES - Oracle Cloud Infrastructure
# ======================================================

variable "tenancy_ocid" {
  description = "The OCID of the Oracle Cloud tenancy"
  type        = string
}

variable "user_ocid" {
  description = "The OCID of the user calling the API"
  type        = string
}

variable "fingerprint" {
  description = "The fingerprint of the API key"
  type        = string
}

variable "private_key_path" {
  description = "The path to the private key file"
  type        = string
}

variable "region" {
  description = "The Oracle Cloud region"
  type        = string
  default     = "us-ashburn-1"
}

variable "environment" {
  description = "Environment name (development, staging, production)"
  type        = string
  default     = "development"
  
  validation {
    condition     = contains(["development", "staging", "production"], var.environment)
    error_message = "Environment must be development, staging, or production."
  }
}

variable "vm_shape" {
  description = "The shape of the compute instance"
  type        = string
  default     = "VM.Standard.A1.Flex"  # Free tier ARM shape
}

variable "vm_count" {
  description = "Number of compute instances to create"
  type        = number
  default     = 1
}

variable "vm_ocpus" {
  description = "Number of OCPUs per instance"
  type        = number
  default     = 4  # Free tier: up to 4 OCPUs
}

variable "vm_memory" {
  description = "Amount of memory per instance in GB"
  type        = number
  default     = 24  # Free tier: up to 24 GB
}

variable "boot_volume_size" {
  description = "Size of the boot volume in GB"
  type        = number
  default     = 120  # Free tier: up to 200 GB total
}

variable "model_volume_size" {
  description = "Size of the model storage volume in GB"
  type        = number
  default     = 100
}

variable "ssh_public_key_path" {
  description = "Path to the SSH public key file"
  type        = string
}

variable "allowed_ssh_cidr" {
  description = "CIDR block allowed for SSH access"
  type        = string
  default     = "0.0.0.0/0"  # Restrict this in production!
}

variable "create_load_balancer" {
  description = "Whether to create a load balancer"
  type        = bool
  default     = false
}
