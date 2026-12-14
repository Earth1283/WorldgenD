package io.github.eath1283.worldgend

import java.io.DataOutput
import java.io.DataOutputStream
import java.io.File
import java.io.OutputStream
import java.security.DigestOutputStream
import java.security.MessageDigest
import java.util.HexFormat
import java.util.Optional
import java.util.zip.GZIPOutputStream

// Compare serialized terrain separately from the live block-position and biome digests.
// Exclude timestamps, entities and other state that can legitimately vary between runs.
internal class SavedDigests(mc: Mc, file: File) : AutoCloseable {
    private val compound = mc.c("net.minecraft.nbt.CompoundTag")
    private val list = mc.c("net.minecraft.nbt.ListTag")
    private val keys = mc.publicMethod(compound, "keySet")
    private val get = mc.publicMethod(compound, "get", String::class.java)
    private val getByte = mc.publicMethod(compound, "getByteOr", String::class.java, Byte::class.java)
    private val getArray = mc.publicMethod(compound, "getLongArray", String::class.java)
    private val getId = mc.publicMethod(list, "getStringOr", Int::class.java, String::class.java)
    private val blockCodec = mc.staticField(mc.c("net.minecraft.world.level.block.state.BlockState"), "CODEC")
    private val nbtOps = mc.staticField(mc.c("net.minecraft.nbt.NbtOps"), "INSTANCE")
    private val parse = mc.publicMethod(
        mc.c("com.mojang.serialization.Decoder"), "parse", mc.c("com.mojang.serialization.DynamicOps"), Any::class.java,
    )
    private val decodedState = mc.publicMethod(mc.c("com.mojang.serialization.DataResult"), "getOrThrow")
    private class Block(val key: String, val poi: String?)
    private val blocks = HashMap<Any, Block>()
    private val poi = SavedPoi(mc)
    private val write = mc.publicMethod(
        mc.c("net.minecraft.nbt.NbtIo"), "writeAnyTag", mc.c("net.minecraft.nbt.Tag"), DataOutput::class.java,
    )
    private val digest = MessageDigest.getInstance("SHA-256")
    private val stream = DataOutputStream(DigestOutputStream(OutputStream.nullOutputStream(), digest))
    private val fingerprints = HashMap<String, ByteArray>()
    private val hash = MessageDigest.getInstance("SHA-256")
    // Optional position-by-position comparison of small vanilla and Orion squares (#93).
    private val samples = System.getProperty("worldgen.sampleBlocks")?.let {
        DataOutputStream(GZIPOutputStream(File(it).outputStream()).buffered())
    }
    private val out = file.bufferedWriter().apply {
        appendLine("x,z,states,biomes,heightmaps,light,decoded_blocks,decoded_biomes,poi," +
            "poi_expected,poi_records,poi_mismatches,starts,references,start_records,reference_records," +
            "structure_pieces,structure_layout,fortress_pieces,starts_without_fortress_flags,spawners_placed,chests_pending")
    }

    private fun tag(compound: Any, key: String) {
        val value = get.call(compound, key)
        if (value == null) stream.writeByte(0) else write.call(null, value, stream)
    }

    private fun finish() = HexFormat.of().formatHex(digest.digest())

    private fun names(value: Any) = (keys.call(value) as Set<*>).map { it as String }.sorted()

    // NBT compounds are maps. Preserve the order of lists, including structure children.
    private fun structureTag(value: Any, maskPieces: Set<Any> = emptySet()) {
        when {
            compound.isInstance(value) -> {
                val fields = if (value in maskPieces) names(value).filterNot { it == "Chest" || it == "Mob" }
                    else names(value)
                stream.writeByte(10)
                stream.writeInt(fields.size)
                for (name in fields) {
                    stream.writeUTF(name)
                    structureTag(get.call(value, name)!!, maskPieces)
                }
            }
            value is List<*> && list.isInstance(value) -> {
                stream.writeByte(9)
                stream.writeInt(value.size)
                for (item in value) structureTag(item!!, maskPieces)
            }
            else -> write.call(null, value, stream)
        }
    }

    private fun structures(chunk: Any) {
        val data = checkNotNull(get.call(chunk, "structures"))
        val starts = checkNotNull(get.call(data, "starts"))
        structureTag(starts)
        val complete = finish()
        out.write(",$complete")
        val references = checkNotNull(get.call(data, "References"))
        var count = 0
        for (name in names(references)) {
            // Each reference list is serialized from a LongSet.
            val positions = (getArray.call(references, name) as Optional<*>).orElseThrow() as LongArray
            stream.writeUTF(name)
            stream.writeInt(positions.size)
            for (pos in positions.sortedArray()) stream.writeLong(pos)
            count += positions.size
        }
        val types = names(starts)
        out.write(",${finish()},${types.size},$count")
        // Placement can change chest and spawner flags. Compare the geometry separately.
        var total = 0
        val fortress = java.util.Collections.newSetFromMap(java.util.IdentityHashMap<Any, Boolean>())
        for (type in types) {
            val start = get.call(starts, type)!!
            val children = get.call(start, "Children") as? List<*> ?: emptyList<Any>()
            stream.writeUTF(type)
            stream.writeInt(children.size)
            for (child in children) {
                tag(child!!, "id")
                tag(child, "BB")
                tag(child, "O")
                tag(child, "GD")
            }
            total += children.size
            if (type == "minecraft:fortress") for (child in children) fortress.add(child!!)
        }
        out.write(",$total,${finish()},${fortress.size}")
        val masked = if (fortress.isEmpty()) complete else {
            structureTag(starts, fortress)
            finish()
        }
        fun count(flag: String) = fortress.count { getByte.call(it, flag, 0.toByte()) == 1.toByte() }
        out.write(",$masked,${count("Mob")},${count("Chest")}")
    }

    // Match BlockStateSnapshot's Y/Z/X order. Disk palette entries never straddle two longs.
    private fun decoded(x: Int, z: Int, sections: List<Any>, biomes: Boolean): String {
        val field = if (biomes) "biomes" else "block_states"
        val count = if (biomes) 64 else 4096
        for (section in sections) {
            val container = get.call(section, field) ?: continue
            val palette = get.call(container, "palette") as List<*>
            check(palette.size in 1..count)
            val states = if (biomes) null else Array(palette.size) { i ->
                blocks.getOrPut(palette[i]!!) {
                    val state = decodedState.call(parse.call(blockCodec, nbtOps, palette[i]))!!
                    Block(state.toString(), poi.type(state))
                }
            }
            val keys = Array(palette.size) { i ->
                val key = states?.get(i)?.key ?: getId.call(palette, i, "") as String
                check(key.isNotEmpty())
                fingerprints.getOrPut(key) { hash.digest(key.toByteArray()) }
            }
            val hasPoi = states?.any { it.poi != null } == true
            val sample = if (biomes) null else samples
            val y = if (hasPoi || sample != null) (getByte.call(section, "Y", Byte.MIN_VALUE) as Byte).toInt() else 0
            if (sample != null) {
                sample.writeInt(x)
                sample.writeInt(z)
                sample.writeByte(y)
                sample.writeShort(states!!.size)
                for (state in states) {
                    val bytes = state.key.toByteArray()
                    sample.writeInt(bytes.size)
                    sample.write(bytes)
                }
            }
            if (keys.size == 1) {
                repeat(count) { digest.update(keys[0]) }
                if (hasPoi) repeat(count) { poi.expect(x, y, z, it, states[0].poi!!) }
                continue
            }
            val data = (getArray.call(container, "data") as Optional<*>).orElseThrow() as LongArray
            val bits = maxOf(if (biomes) 1 else 4, Int.SIZE_BITS - (keys.size - 1).countLeadingZeroBits())
            val perWord = Long.SIZE_BITS / bits
            check(data.size == (count + perWord - 1) / perWord)
            val mask = (1 shl bits) - 1
            for (i in 0 until count) {
                val slot = (data[i / perWord] ushr ((i % perWord) * bits)).toInt() and mask
                digest.update(keys[slot])
                sample?.writeShort(slot)
                if (hasPoi) states[slot].poi?.let { poi.expect(x, y, z, i, it) }
            }
        }
        return finish()
    }

    fun record(x: Int, z: Int, chunk: Any, sections: List<Any>, poiTag: Any?) {
        out.write("$x,$z,")
        for (field in listOf("block_states", "biomes")) {
            for (section in sections) {
                if (get.call(section, field) == null) continue
                tag(section, "Y")
                tag(section, field)
            }
            out.write(finish() + ",")
        }
        check(get.call(chunk, "Heightmaps") != null) { "Missing heightmaps at $x,$z" }
        tag(chunk, "Heightmaps")
        out.write(finish() + ",")
        tag(chunk, "isLightOn")
        for (section in sections) {
            tag(section, "Y")
            tag(section, "SkyLight")
            tag(section, "BlockLight")
        }
        out.write(finish() + ",")
        val ordered = sections.sortedBy { getByte.call(it, "Y", Byte.MIN_VALUE) as Byte }
        out.write(decoded(x, z, ordered, false) + ",")
        out.write(decoded(x, z, ordered, true) + ",")
        if (poiTag != null) {
            tag(poiTag, "Sections")
            out.write(finish())
        }
        poi.audit(poiTag?.let { get.call(it, "Sections") }, out)
        structures(chunk)
        out.newLine()
    }

    override fun close() {
        try {
            samples?.close()
        } finally {
            out.close()
        }
    }
}

// A matching pair of worlds could both be missing the same points of interest.
// Derive the expected positions from the saved blocks with this server's own registry.
private class SavedPoi(mc: Mc) {
    private val types = mc.c("net.minecraft.world.entity.ai.village.poi.PoiTypes")
    private val forState = mc.publicMethod(types, "forState", mc.c("net.minecraft.world.level.block.state.BlockState"))
    private val unwrap = mc.publicMethod(mc.c("net.minecraft.core.Holder"), "unwrapKey")
    private val identifier = mc.publicMethod(mc.c("net.minecraft.resources.ResourceKey"), "identifier")
    private val compound = mc.c("net.minecraft.nbt.CompoundTag")
    private val keys = mc.publicMethod(compound, "keySet")
    private val get = mc.publicMethod(compound, "get", String::class.java)
    private val getPos = mc.publicMethod(compound, "getIntArray", String::class.java)
    private val getType = mc.publicMethod(compound, "getStringOr", String::class.java, String::class.java)
    private data class Position(val x: Int, val y: Int, val z: Int)
    private val expected = HashMap<Position, String>()

    fun type(state: Any): String? {
        val holder = (forState.call(null, state) as Optional<*>).orElse(null) ?: return null
        val key = (unwrap.call(holder) as Optional<*>).orElseThrow()
        return identifier.call(key).toString()
    }

    fun expect(cx: Int, sy: Int, cz: Int, slot: Int, type: String) {
        val pos = Position(cx * 16 + (slot and 15), sy * 16 + (slot ushr 8), cz * 16 + ((slot ushr 4) and 15))
        check(expected.put(pos, type) == null) { "Duplicate POI block at $pos" }
    }

    fun audit(sections: Any?, out: Appendable) {
        val count = expected.size
        var records = 0
        var mismatches = 0
        if (sections != null) for (key in keys.call(sections) as Set<*>) {
            val section = get.call(sections, key)
            val entries = get.call(section, "Records") as List<*>? ?: continue
            for (record in entries) {
                val xyz = (getPos.call(record, "pos") as Optional<*>).orElseThrow() as IntArray
                check(xyz.size == 3 && (xyz[1] shr 4).toString() == key)
                val found = expected.remove(Position(xyz[0], xyz[1], xyz[2]))
                if (found != getType.call(record, "type", "")) mismatches++
                records++
            }
        }
        out.append(",$count,$records,${mismatches + expected.size}")
        expected.clear()
    }
}
