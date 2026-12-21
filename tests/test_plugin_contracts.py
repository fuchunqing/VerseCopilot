import unittest
from core.integrations.contracts import compare
from core.integrations.starbox.baseline import CONTRACT
from core.integrations.starbox.server import MobileBridgeServer
from core import mobile_bridge


class PluginContractTests(unittest.TestCase):
    def test_same(self):
        self.assertIs(mobile_bridge.MobileBridgeServer, MobileBridgeServer)
        self.assertEqual(compare(CONTRACT,dict(CONTRACT))["state"],"same")

    def test_extend(self):
        result = compare(CONTRACT,dict(CONTRACT,extra="GET"))
        self.assertEqual((result["state"],result["added"]),("extend",["extra"]))

    def test_removed_and_changed(self):
        current = dict(CONTRACT)
        current.pop("/api/session")
        current["/events"] = "POST"
        result = compare(CONTRACT,current)
        self.assertEqual(result["state"],"review")
        self.assertEqual(result["removed"],["/api/session"])
        self.assertEqual(result["changed"],["/events"])
