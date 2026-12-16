import csv
import io
import unittest

from app.cleaner import (
    clean_amount,
    clean_and_validate_email,
    clean_city,
    clean_person_names,
    clean_phone,
    process_csv_bytes,
)


class TestCleanCSVEngine(unittest.TestCase):
    def test_person_names_compound_and_particles(self):
        self.assertEqual(clean_person_names(full_name_raw="  jEaN   dUpOnT  "), ("Jean", "DUPONT"))
        self.assertEqual(clean_person_names(full_name_raw="mArIe-cLaIrE mArTiN"), ("Marie-Claire", "MARTIN"))
        self.assertEqual(
            clean_person_names(full_name_raw="jEaN-bApTiStE de la fOnTaInE"),
            ("Jean-Baptiste", "DE LA FONTAINE"),
        )
        self.assertEqual(clean_person_names(first_name_raw="sOpHiE", last_name_raw="laurent"), ("Sophie", "LAURENT"))

    def test_email_validation_and_typo_suggestions(self):
        res_ok = clean_and_validate_email("  JEAN.DUPONT@GMAIL.COM ", check_mx=False)
        self.assertTrue(res_ok["is_valid"])
        self.assertEqual(res_ok["email"], "jean.dupont@gmail.com")

        res_typo = clean_and_validate_email("lucas@gmial.com", check_mx=False)
        self.assertFalse(res_typo["is_valid"])
        self.assertEqual(res_typo["status"], "Typo domaine")
        self.assertEqual(res_typo["suggestion"], "lucas@gmail.com")

        res_disp = clean_and_validate_email("test@yopmail.com", check_mx=False)
        self.assertFalse(res_disp["is_valid"])
        self.assertEqual(res_disp["status"], "Jetable")

        res_space = clean_and_validate_email("lucas bernard@outlook.fr", check_mx=False)
        self.assertFalse(res_space["is_valid"])

    def test_phone_normalization(self):
        self.assertEqual(clean_phone("0612345678", "fr_national"), ("06 12 34 56 78", True, True))
        self.assertEqual(clean_phone("+33 6 45 78 12 36", "fr_national"), ("06 45 78 12 36", True, True))
        self.assertEqual(clean_phone("655443322", "fr_national"), ("06 55 44 33 22", True, True))
        self.assertEqual(clean_phone("06.12.34.56.78", "e164"), ("+33612345678", True, True))

    def test_city_and_amount(self):
        self.assertEqual(clean_city("aIx-eN-pRoVeNcE"), "Aix-en-Provence")
        self.assertEqual(clean_city("sAiNt-éTiEnNe"), "Saint-Étienne")
        self.assertEqual(clean_amount("1 250,50 €"), (1250.5, "1250.50"))
        self.assertEqual(clean_amount("450.00$"), (450.0, "450.00"))
        self.assertEqual(clean_amount("N/A (erreur)"), (None, "Erreur montant"))

    def test_full_sample_csv_pipeline(self):
        with open("CleanCSV_Studio_V1/samples/clients_bruts_test.csv", "rb") as f:
            raw = f.read()

        res = process_csv_bytes(
            raw_bytes=raw,
            check_mx=False,
            dedupe_mode="mark",
            phone_format="fr_national",
            export_delimiter=";",
            export_filter="all",
            is_pro=False,
        )
        stats = res["stats"]
        self.assertEqual(stats["total_input_rows"], 15)
        self.assertEqual(stats["processed_rows"], 15)
        self.assertFalse(stats["truncated"])
        # 3 duplicates: Jean Dupont (row 5), Marie-Claire Martin (row 10), Sophie Laurent (row 14)
        self.assertEqual(stats["duplicate_count"], 3)
        # 4 invalid emails: gmial.com (row 3), missing @ (row 6), yopmail.com (row 8), hotnail.com (row 12)
        self.assertEqual(stats["invalid_email_count"], 4)
        # Remaining exploitable rows: 15 - 3 - 4 = 8
        self.assertEqual(stats["exploitable_count"], 8)

    def test_dedupe_remove_and_freemium_limit(self):
        lines = ["Nom complet,Email,Montant"]
        for i in range(60):
            email = "dup@example.com" if i in (1, 2) else f"user{i}@example.com"
            lines.append(f"User {i},{email},100")
        raw = "\n".join(lines).encode("utf-8")

        # Free mode -> truncated at 50 rows
        res_free = process_csv_bytes(raw, check_mx=False, dedupe_mode="remove", is_pro=False)
        self.assertTrue(res_free["stats"]["truncated"])
        self.assertEqual(res_free["stats"]["processed_rows"], 50)
        self.assertEqual(res_free["stats"]["duplicate_count"], 1)
        self.assertEqual(len(res_free["rows"]), 49)

        # Pro mode -> processes all 60 rows
        res_pro = process_csv_bytes(raw, check_mx=False, dedupe_mode="remove", is_pro=True)
        self.assertFalse(res_pro["stats"]["truncated"])
        self.assertEqual(res_pro["stats"]["processed_rows"], 60)
        self.assertEqual(len(res_pro["rows"]), 59)

    def test_empty_or_invalid_csv_raises(self):
        with self.assertRaises(ValueError):
            process_csv_bytes(b"", check_mx=False)
        with self.assertRaises(ValueError):
            process_csv_bytes(b"Nom;Email\n", check_mx=False)


if __name__ == "__main__":
    unittest.main()
