import FleetKernel.Machine
import FleetKernel.Json.DispatchQueue

/-! The machines the kernel serves. Each next adapter is one new file Json/<Name>.lean and ONE new
list entry; the pending names are listed in docs/plans/fleet-kernel.md. -/

namespace FleetKernel

def machines : List Machine := [FleetKernel.Json.DispatchQueue.machine]

def findMachine (name : String) : Option Machine :=
  machines.find? (fun m => m.name == name)

end FleetKernel
