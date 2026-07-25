import random
from time import time

from enigma import eTimer, eServiceReference, eServiceCenter

from Screens.InfoBar import InfoBar
from Screens.Screen import Screen
from Components.ActionMap import ActionMap
from Components.Label import Label
from Components.MenuList import MenuList
from Plugins.Plugin import PluginDescriptor


def _serviceHandler():
	return eServiceCenter.getInstance()


def getBouquets():
	"""Returns a list of (name, eServiceReference) for TV bouquets."""
	bouquets = []
	root = eServiceReference('1:7:1:0:0:0:0:0:0:0:FROM BOUQUET "bouquets.tv" ORDER BY bouquet')
	serviceHandler = _serviceHandler()
	lst = serviceHandler.list(root)
	if lst is None:
		return bouquets
	while True:
		s = lst.getNext()
		if not s.valid():
			break
		if s.flags & eServiceReference.isDirectory:
			info = serviceHandler.info(s)
			name = info.getName(s) if info else s.toString()
			bouquets.append((name, s))
	return bouquets


def getServicesInBouquet(bouquetRef):
	"""Returns a list of (name, eServiceReference) for playable services in a bouquet."""
	services = []
	serviceHandler = _serviceHandler()
	lst = serviceHandler.list(bouquetRef)
	if lst is None:
		return services
	while True:
		s = lst.getNext()
		if not s.valid():
			break
		if s.flags & (eServiceReference.isMarker | eServiceReference.isDirectory):
			continue  # skip markers/sub-bouquets - only want directly playable services
		info = serviceHandler.info(s)
		name = info.getName(s) if info else s.toString()
		services.append((name, s))
	return services


class ZapStressBouquetSelect(Screen):
	skin = """
	<screen name="ZapStressBouquetSelect" resolution="1280,720" position="center,center" size="600,500" title="Zap Stress Test - Select Bouquet">
		<widget name="list" position="10,10" size="580,440" scrollbarMode="showOnDemand" font="Regular;22" itemHeight="30"/>
		<panel position="0,e-40" size="e,40">
			<panel name="__DynamicColorButtonTemplate__"/>
		</panel>
	</screen>"""

	def __init__(self, session):
		Screen.__init__(self, session)
		self["key_red"] = Label("Cancel")
		self.bouquets = getBouquets()
		self["list"] = MenuList([name for name, ref in self.bouquets])
		self["actions"] = ActionMap(["SetupActions"], {
			"ok": self.select,
			"save": self.select,
			"cancel": self.close,
		}, -1)
		self.onLayoutFinish.append(self.selectCurrentBouquet)

	def selectCurrentBouquet(self):
		currentRoot = self._getCurrentBouquetRef()
		if currentRoot is None:
			return
		currentKey = currentRoot.toCompareString()
		for idx, (name, ref) in enumerate(self.bouquets):
			if ref.toCompareString() == currentKey:
				self["list"].moveToIndex(idx)
				return

	def _getCurrentBouquetRef(self):
		if InfoBar.instance is None:
			return None
		servicelist = getattr(InfoBar.instance, "servicelist", None)
		if servicelist is None:
			return None
		return servicelist.getRoot()

	def select(self):
		idx = self["list"].getSelectionIndex()
		if idx is None or idx >= len(self.bouquets):
			return
		name, ref = self.bouquets[idx]
		self.session.open(ZapStressScreen, name, ref)


class ZapStressScreen(Screen):
	skin = """
	<screen name="ZapStressScreen" resolution="1280,720" position="center,center" size="900,600" title="Zap Stress Test">
		<widget name="status" position="10,10" size="880,60" font="Regular;20" halign="left" valign="top"/>
		<widget name="log" position="10,90" size="880,470" font="Console;16" halign="left" valign="top"/>
		<panel position="0,e-40" size="e,40">
			<panel name="__DynamicColorButtonTemplate__"/>
		</panel>
	</screen>"""

	STEP_MS = 200
	MIN_ALLOWED_MS = 100
	MAX_ALLOWED_MS = 20000

	def __init__(self, session, bouquetName, bouquetRef):
		Screen.__init__(self, session)
		self.bouquetName = bouquetName
		self.services = getServicesInBouquet(bouquetRef)
		self.running = False
		self.zapCount = 0
		self.errorCount = 0
		self.startTime = None
		self.lastRef = None
		self._logLines = []

		self.minIntervalMs = 800
		self.maxIntervalMs = 4000

		self["status"] = Label("")
		self["log"] = Label("")
		self["key_green"] = Label("Start")
		self["key_red"] = Label("Close")

		self["actions"] = ActionMap(["SetupActions"], {
			"cancel": self.closeScreen,
			"save": self.toggle,
			"ok": self.toggle,
			"deleteBackward": self.decreaseInterval,
			"deleteForward": self.increaseInterval,
		}, -1)

		self.updateStatus()

		self.zapTimer = eTimer()
		self.zapTimer.callback.append(self.doZap)

	def log(self, msg):
		line = f"[{self.zapCount}] {msg}"
		print(f"[ZapStressTest] {line}")
		self._logLines.append(line)
		self._logLines = self._logLines[-20:]
		self["log"].setText("\n".join(self._logLines))

	def updateStatus(self):
		state = "running" if self.running else "stopped"
		self["status"].setText(
			f"Bouquet: {self.bouquetName} ({len(self.services)} services) - {state}\n"
			f"Interval: {self.minIntervalMs}-{self.maxIntervalMs}ms  ('<' / '>' to adjust, step {self.STEP_MS}ms)"
		)

	def decreaseInterval(self):
		self.minIntervalMs = max(self.MIN_ALLOWED_MS, self.minIntervalMs - self.STEP_MS)
		self.maxIntervalMs = max(self.minIntervalMs + self.STEP_MS, self.maxIntervalMs - self.STEP_MS)
		self.updateStatus()

	def increaseInterval(self):
		self.maxIntervalMs = min(self.MAX_ALLOWED_MS, self.maxIntervalMs + self.STEP_MS)
		self.minIntervalMs = min(self.maxIntervalMs - self.STEP_MS, self.minIntervalMs + self.STEP_MS)
		self.updateStatus()

	def toggle(self):
		self.stop() if self.running else self.start()

	def start(self):
		if not self.services:
			self.log("No playable services found in this bouquet - aborting.")
			return
		self.running = True
		self.startTime = time()
		self.zapCount = 0
		self.errorCount = 0
		self["key_green"].setText("Stop")
		self.log(f"Starting random zap through {len(self.services)} services "
				f"(interval {self.minIntervalMs}-{self.maxIntervalMs}ms)...")
		self.updateStatus()
		self.scheduleNext(0)

	def stop(self):
		self.running = False
		self.zapTimer.stop()
		self["key_green"].setText("Start")
		elapsed = time() - self.startTime if self.startTime else 0
		self.log(f"Stopped. {self.zapCount} zaps in {elapsed:.1f}s, {self.errorCount} errors.")
		self.updateStatus()

	def scheduleNext(self, delay_ms=None):
		if delay_ms is None:
			delay_ms = random.randint(self.minIntervalMs, self.maxIntervalMs)
		self.zapTimer.start(delay_ms, True)

	def doZap(self):
		if not self.running:
			return
		name, ref = random.choice(self.services)
		if len(self.services) > 1 and self.lastRef is not None:
			tries = 0
			while ref.toCompareString() == self.lastRef.toCompareString() and tries < 5:
				name, ref = random.choice(self.services)
				tries += 1
		self.lastRef = ref
		self.zapCount += 1
		try:
			result = self.session.nav.playService(ref)
			self.log(f"zap -> {name}  (playService returned {result})")
		except Exception as e:
			self.errorCount += 1
			self.log(f"EXCEPTION zapping to {name}: {e}")
		if self.running:
			self.scheduleNext()

	def closeScreen(self):
		self.stop()
		self.close()


def main(session, **kwargs):
	session.open(ZapStressBouquetSelect)


def Plugins(**kwargs):
	return [PluginDescriptor(
		name="Zap Stress Test",
		description="Randomly zap through a chosen bouquet, to exercise Navigation/playService under load",
		where=PluginDescriptor.WHERE_PLUGINMENU,
		fnc=main,
	)]