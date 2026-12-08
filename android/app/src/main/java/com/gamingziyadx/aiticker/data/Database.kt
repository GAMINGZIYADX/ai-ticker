package com.gamingziyadx.aiticker.data

import android.content.Context
import androidx.room.AutoMigration
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Index
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.Room
import androidx.room.RoomDatabase
import kotlinx.coroutines.flow.Flow

/** One headline. Timestamps are ISO-8601 UTC strings ("2026-12-07T18:00:00Z"), like the PC database. */
@Entity(tableName = "items", indices = [Index("publishedAt"), Index("feedUrl"), Index("company")])
data class Item(
    @PrimaryKey val id: String,            // SHA-1 of the canonical URL (same as the PC app)
    val company: String,
    val title: String,
    val url: String,
    val source: String,
    val feedUrl: String,
    val publishedAt: String,
    val fetchedAt: String,
    val read: Boolean = false,
    val starred: Boolean = false,
    val notified: Int = 0,                 // 0 pending, 1 notified/seeded, 2 skipped, 3 never (feed notify = none)
    val imageUrl: String? = null,          // article photo, if the feed has one (schema v2)
)

/** Per-feed state: first-seed marker + feed health. */
@Entity(tableName = "feeds")
data class FeedState(
    @PrimaryKey val url: String,
    val company: String,
    val name: String,
    val seededAt: String? = null,
    val lastSuccessAt: String? = null,
    val lastFailureAt: String? = null,
    val lastError: String? = null,
    val lastCount: Int? = null,
)

/** Ids removed by retention / the item cap, so a feed that still lists them can't re-add them as "new". */
@Entity(tableName = "pruned")
data class Pruned(@PrimaryKey val id: String, val prunedAt: String)

@Dao
interface ItemDao {
    @Insert(onConflict = OnConflictStrategy.IGNORE)
    suspend fun insert(item: Item): Long

    @Query("SELECT EXISTS(SELECT 1 FROM pruned WHERE id = :id)")
    suspend fun isPruned(id: String): Boolean

    @Query("SELECT * FROM items ORDER BY publishedAt DESC LIMIT :limit")
    fun observeLatest(limit: Int): Flow<List<Item>>

    @Query("SELECT * FROM items WHERE starred = 1 ORDER BY publishedAt DESC")
    fun observeStarred(): Flow<List<Item>>

    @Query("SELECT * FROM items WHERE id = :id")
    suspend fun get(id: String): Item?

    @Query("UPDATE items SET read = 1 WHERE id = :id")
    suspend fun markRead(id: String)

    @Query("UPDATE items SET read = 1 WHERE read = 0")
    suspend fun markAllRead()

    @Query("UPDATE items SET starred = :starred WHERE id = :id")
    suspend fun setStarred(id: String, starred: Boolean)

    @Query("SELECT * FROM items WHERE notified = 0 ORDER BY publishedAt")
    suspend fun pendingNotifications(): List<Item>

    @Query("UPDATE items SET notified = :value WHERE id IN (:ids)")
    suspend fun setNotified(ids: List<String>, value: Int)

    // ---- retention: starred items are kept forever
    @Query("INSERT OR IGNORE INTO pruned(id, prunedAt) SELECT id, :now FROM items WHERE publishedAt < :cutoff AND starred = 0")
    suspend fun tombstoneOld(cutoff: String, now: String)

    @Query("DELETE FROM items WHERE publishedAt < :cutoff AND starred = 0")
    suspend fun deleteOld(cutoff: String): Int

    @Query("SELECT id FROM items WHERE starred = 0 ORDER BY publishedAt DESC LIMIT -1 OFFSET :keep")
    suspend fun overflowIds(keep: Int): List<String>

    @Query("INSERT OR IGNORE INTO pruned(id, prunedAt) VALUES (:id, :now)")
    suspend fun tombstone(id: String, now: String)

    @Query("DELETE FROM items WHERE id IN (:ids)")
    suspend fun delete(ids: List<String>)

    @Query("DELETE FROM pruned WHERE prunedAt < :before")
    suspend fun expireTombstones(before: String)

    @Query("SELECT COUNT(*) FROM items")
    suspend fun count(): Int

    /** Fills in photos for items stored before schema v2 (or before the feed added one). */
    @Query("UPDATE items SET imageUrl = :url WHERE id = :id AND imageUrl IS NULL")
    suspend fun setImageIfMissing(id: String, url: String)
}

@Dao
interface FeedDao {
    @Query("SELECT * FROM feeds WHERE url = :url")
    suspend fun get(url: String): FeedState?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(state: FeedState)

    @Query("SELECT * FROM feeds ORDER BY company, name")
    fun observeAll(): Flow<List<FeedState>>
}

@Database(
    entities = [Item::class, FeedState::class, Pruned::class],
    version = 2,
    exportSchema = true,
    autoMigrations = [AutoMigration(from = 1, to = 2)],   // v2: items.imageUrl
)
abstract class AppDatabase : RoomDatabase() {
    abstract fun items(): ItemDao
    abstract fun feeds(): FeedDao

    companion object {
        fun create(context: Context): AppDatabase =
            Room.databaseBuilder(context, AppDatabase::class.java, "aiticker.db").build()
    }
}
