from django.core.management.base import BaseCommand

from workshop.models import Service, ServiceCategory


CATALOG = (
    (
        "maintenance",
        "Maintenance",
        "Scheduled servicing and routine vehicle care.",
        "periodic-maintenance",
        "Periodic maintenance",
        "Oil, filters, fluids and a clear inspection report.",
        90,
    ),
    (
        "mechanical",
        "Mechanical",
        "Mechanical inspection and repair.",
        "mechanical-repair",
        "Mechanical repair",
        "Diagnosis and repair for engine, suspension and driveline concerns.",
        120,
    ),
    (
        "diagnostics",
        "Diagnostics",
        "Computer scanning and electrical fault finding.",
        "electrical-diagnostics",
        "Electrical diagnostics",
        "Computer scanning and electrical fault finding.",
        60,
    ),
    (
        "comfort",
        "Comfort",
        "Air conditioning and cabin comfort services.",
        "ac-service",
        "AC service",
        "Air conditioning inspection and cooling system service.",
        75,
    ),
    (
        "safety",
        "Safety",
        "Brake, tyre and wheel safety services.",
        "brakes-tyres",
        "Brakes and tyres",
        "Brake inspection, tyre care and wheel alignment.",
        60,
    ),
    (
        "body-work",
        "Body work",
        "Body repair and paint assessment.",
        "body-paint",
        "Body work and paint",
        "Assessment and repair for dents, scratches and paintwork.",
        180,
    ),
    (
        "care",
        "Care",
        "Cleaning, detailing and protective treatments.",
        "detailing-care",
        "Detailing and care",
        "Interior cleaning, polishing and protective treatments.",
        120,
    ),
    (
        "inspection",
        "Inspection",
        "Vehicle health checks and pre-purchase inspections.",
        "inspection-testing",
        "Inspection and testing",
        "Vehicle health checks and pre-purchase inspections.",
        60,
    ),
    (
        "roadside",
        "Roadside",
        "Emergency assistance and recovery coordination.",
        "emergency-assistance",
        "Emergency assistance",
        "Roadside support and recovery coordination.",
        45,
    ),
    (
        "accessories",
        "Accessories",
        "Accessory consultation and installation.",
        "accessories-installation",
        "Accessories",
        "Accessory consultation and installation.",
        60,
    ),
)


class Command(BaseCommand):
    help = "Seed the blueprint service categories without inventing prices."

    def handle(self, *args, **options):
        created_categories = 0
        created_services = 0
        for position, item in enumerate(CATALOG):
            category_slug, category_name, summary, service_slug, service_name, description, minutes = item
            category, created = ServiceCategory.objects.get_or_create(
                slug=category_slug,
                defaults={"name": category_name, "summary": summary, "position": position},
            )
            created_categories += int(created)
            _, created = Service.objects.get_or_create(
                slug=service_slug,
                defaults={
                    "category": category,
                    "name": service_name,
                    "description": description,
                    "estimated_minutes": minutes,
                    "starting_price_aed": None,
                },
            )
            created_services += int(created)

        self.stdout.write(
            self.style.SUCCESS(
                f"Catalog ready: {created_categories} categories and {created_services} services added. "
                "Prices remain unset."
            )
        )
