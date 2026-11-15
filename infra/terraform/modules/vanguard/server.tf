# Lightsail server that runs the backend + Caddy (docker compose). The OS is
# configured over SSH by deploy/scripts/bootstrap-server.sh, not by Terraform.

resource "aws_lightsail_key_pair" "admin" {
  name       = "${local.name}-admin"
  public_key = var.admin_ssh_public_key
}

resource "aws_lightsail_instance" "api" {
  name              = "${local.name}-api"
  availability_zone = var.availability_zone
  blueprint_id      = var.instance_blueprint_id
  bundle_id         = var.instance_bundle_id
  key_pair_name     = aws_lightsail_key_pair.admin.name

  lifecycle {
    # A new OS image or key pair would replace the server; change those on purpose only.
    ignore_changes = [blueprint_id, key_pair_name]
  }
}

resource "aws_lightsail_static_ip" "api" {
  name = "${local.name}-api-ip"
}

resource "aws_lightsail_static_ip_attachment" "api" {
  static_ip_name = aws_lightsail_static_ip.api.name
  instance_name  = aws_lightsail_instance.api.name
}

# Replaces the whole instance firewall: SSH (key-only + fail2ban), HTTP, HTTPS, HTTP/3.
resource "aws_lightsail_instance_public_ports" "api" {
  instance_name = aws_lightsail_instance.api.name

  port_info {
    protocol  = "tcp"
    from_port = 22
    to_port   = 22
    cidrs     = var.ssh_allowed_cidrs
  }

  port_info {
    protocol  = "tcp"
    from_port = 80
    to_port   = 80
  }

  port_info {
    protocol  = "tcp"
    from_port = 443
    to_port   = 443
  }

  port_info {
    protocol  = "udp"
    from_port = 443
    to_port   = 443
  }
}

locals {
  server_ip = aws_lightsail_static_ip.api.ip_address
  api_host  = coalesce(var.api_domain, "api.${replace(local.server_ip, ".", "-")}.sslip.io")
}
